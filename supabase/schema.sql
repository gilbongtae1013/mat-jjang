begin;

create table if not exists public.game_accounts (
  id bigint generated always as identity primary key,
  nickname text not null unique check (char_length(nickname) between 2 and 24),
  salt text not null,
  password_hash text not null,
  virtual_phone text not null check (virtual_phone ~ '^000-[0-9]{4}-[0-9]{4}$')
);

create table if not exists public.game_sessions (
  token text primary key,
  user_id bigint not null references public.game_accounts(id) on delete cascade,
  expires timestamptz not null
);

create table if not exists public.game_queue (
  user_id bigint primary key references public.game_accounts(id) on delete cascade,
  neighborhood text not null check (char_length(neighborhood) between 1 and 60),
  joined timestamptz not null default clock_timestamp()
);

create table if not exists public.game_matches (
  id bigint generated always as identity primary key,
  a bigint not null references public.game_accounts(id) on delete cascade,
  b bigint not null references public.game_accounts(id) on delete cascade,
  neighborhood text not null,
  result_a text check (result_a in ('win', 'loss')),
  result_b text check (result_b in ('win', 'loss')),
  winner bigint check (winner in (a, b)),
  check (a <> b)
);

alter table public.game_accounts enable row level security;
alter table public.game_sessions enable row level security;
alter table public.game_queue enable row level security;
alter table public.game_matches enable row level security;
revoke all on public.game_accounts, public.game_sessions, public.game_queue, public.game_matches
  from public, anon, authenticated;
grant select, insert on public.game_accounts to service_role;
grant usage on sequence public.game_accounts_id_seq, public.game_matches_id_seq to service_role;
grant select, insert, delete on public.game_sessions to service_role;
grant select, insert, update, delete on public.game_queue to service_role;
grant select, insert, update on public.game_matches to service_role;

create index if not exists game_queue_order on public.game_queue(neighborhood, joined, user_id);
create index if not exists game_matches_a on public.game_matches(a, id desc);
create index if not exists game_matches_b on public.game_matches(b, id desc);

create or replace function public.game_request(
  action text, session_token text, data jsonb default '{}'::jsonb
) returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
  player public.game_accounts%rowtype;
  active public.game_matches%rowtype;
  opponent record;
  other_id bigint;
  waiting text;
  current_match jsonb;
  match_history jsonb;
begin
  -- 요청이 동시에 도착해도 한 계정이 두 대결에 들어가지 않게 합니다.
  if action <> 'state' then
    perform pg_catalog.pg_advisory_xact_lock(81214001);
  end if;

  select a.* into player from public.game_sessions s
  join public.game_accounts a on a.id = s.user_id
  where s.token = session_token and s.expires > now();

  if player.id is null then
    if action = 'state' then return jsonb_build_object('user', null); end if;
    return jsonb_build_object('status', 401, 'error', '로그인해 주세요.');
  end if;

  select * into active from public.game_matches m
  where (m.a = player.id or m.b = player.id) and m.winner is null;

  case action
    when 'state' then null;
    when 'logout' then
      delete from public.game_sessions where token = session_token;
      delete from public.game_queue where user_id = player.id;
      return jsonb_build_object('user', null);
    when 'cancel' then
      delete from public.game_queue where user_id = player.id;
    when 'queue' then
      if active.id is not null then
        return jsonb_build_object('status', 409, 'error', '진행 중인 대결의 결과를 먼저 입력해 주세요.');
      end if;
      select q.user_id into other_id from public.game_queue q
      where q.neighborhood = data->>'neighborhood' and q.user_id <> player.id
      order by q.joined, q.user_id limit 1;
      if other_id is not null then
        delete from public.game_queue where user_id in (player.id, other_id);
        insert into public.game_matches(a, b, neighborhood)
        values (other_id, player.id, data->>'neighborhood') returning * into active;
      else
        insert into public.game_queue(user_id, neighborhood)
        values (player.id, data->>'neighborhood')
        on conflict (user_id) do update
          set neighborhood = excluded.neighborhood, joined = excluded.joined;
      end if;
    when 'result' then
      if active.id is null or active.id::text <> data->>'id' then
        return jsonb_build_object('status', 409, 'error', '진행 중인 대결을 다시 확인해 주세요.');
      end if;
      if active.a = player.id then
        active.result_a := data->>'result';
      else
        active.result_b := data->>'result';
      end if;
      if active.result_a <> active.result_b then
        active.winner := case when active.result_a = 'win' then active.a else active.b end;
      end if;
      update public.game_matches set
        result_a = active.result_a, result_b = active.result_b, winner = active.winner
      where id = active.id;
    else
      return jsonb_build_object('status', 404, 'error', '요청을 찾을 수 없습니다.');
  end case;

  select neighborhood into waiting from public.game_queue where user_id = player.id;
  if active.id is not null and active.winner is null then
    other_id := case when active.a = player.id then active.b else active.a end;
    select nickname, virtual_phone into opponent from public.game_accounts where id = other_id;
    current_match := jsonb_build_object(
      'id', active.id, 'opponent', opponent.nickname, 'opponentPhone', opponent.virtual_phone,
      'neighborhood', active.neighborhood,
      'result', case when active.a = player.id then active.result_a else active.result_b end,
      'opponentSubmitted', case when active.a = player.id then active.result_b else active.result_a end is not null
    );
  end if;

  select coalesce(jsonb_agg(jsonb_build_object(
    'id', m.id, 'neighborhood', m.neighborhood, 'opponent', o.nickname, 'won', m.winner = player.id
  ) order by m.id desc), '[]'::jsonb) into match_history
  from public.game_matches m
  join public.game_accounts o on o.id = case when m.a = player.id then m.b else m.a end
  where (m.a = player.id or m.b = player.id) and m.winner is not null;

  return jsonb_build_object(
    'user', player.nickname, 'match', current_match, 'waiting', waiting, 'history', match_history
  );
end;
$$;

revoke all on function public.game_request(text, text, jsonb) from public, anon, authenticated;
grant execute on function public.game_request(text, text, jsonb) to service_role;

commit;
