const accountForm = document.querySelector('#account-form');
const matchForm = document.querySelector('#task-form');
const playerArea = document.querySelector('#player-area');
const matchError = document.querySelector('#match-error');
const matchStatus = document.querySelector('#match-status');
const matchedOpponent = document.querySelector('#matched-opponent');
const opponentLabel = document.querySelector('#opponent-label');
const resultDialog = document.querySelector('#result-dialog');
const resultError = document.querySelector('#result-error');
const resultButton = document.querySelector('#open-result');
const cancelButton = document.querySelector('#cancel');
const summary = document.querySelector('#record-summary');
const historyList = document.querySelector('#record-history');
let current = { user: null };
let pending = false;
let revision = 0;
let resultMatchId = null;

async function request(path, data) {
  const options = data === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data)
  };
  let response;
  try {
    response = await fetch('/api/' + path, options);
  } catch {
    throw new Error('서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.');
  }
  if (!response.headers.get('Content-Type')?.includes('application/json')) {
    throw new Error('맞짱 서버 주소(http://127.0.0.1:8765)에서 다시 열어 주세요.');
  }
  const body = await response.json();
  if (!response.ok) throw new Error(body.error);
  return body;
}

function showError(element, message = '') {
  element.hidden = !message;
  if (element.textContent !== message) element.textContent = message;
}

function updateText(element, value) {
  if (element.textContent !== value) element.textContent = value;
}

// 상대의 신청과 결과는 주기적으로 서버에서 확인합니다.
async function refresh() {
  if (pending) return;
  const started = revision;
  try {
    const latest = await request('state');
    if (started === revision) render(latest);
  } catch (error) {
    if (started === revision) showError(matchError, error.message);
  }
}

async function change(path, data = {}, errorBox = matchError) {
  if (pending) return false;
  pending = true;
  revision++;
  showError(errorBox);
  try {
    render(await request(path, data));
    return true;
  } catch (error) {
    showError(errorBox, error.message);
    return false;
  } finally {
    pending = false;
  }
}

function render(next) {
  const previous = current;
  current = next;
  accountForm.hidden = Boolean(next.user);
  playerArea.hidden = !next.user;
  if (resultDialog.open && resultMatchId !== next.match?.id) resultDialog.close();
  if (next.user) {
    updateText(document.querySelector('#greeting'), next.user + ' · 가상 대결');
    const match = next.match;
    // 매칭 중인 상대의 별명 바로 뒤에만 번호를 표시합니다.
    matchedOpponent.hidden = !match;
    const opponentText = match ? match.opponent + ' (' + (match.opponentPhone || '번호 미등록') + ')' : '';
    updateText(opponentLabel, opponentText);
    matchForm.hidden = Boolean(match || next.waiting);
    cancelButton.hidden = !next.waiting;
    resultButton.hidden = !match;
    resultButton.textContent = match?.result ? '결과 수정' : '결과 입력';
    let status = '동네 이름을 입력해 매칭을 신청하세요.';
    if (next.waiting) status = next.waiting + ' · 상대를 찾는 중입니다.';
    if (match) {
      status = '매칭되었습니다. ';
      if (match.result && match.opponentSubmitted) status += '두 결과가 같아 확인이 필요합니다.';
      else if (match.result) status += '상대의 결과를 기다리는 중입니다.';
      else status += '대결이 끝나면 결과를 입력해 주세요.';
    }
    updateText(matchStatus, status);
  }
  if (previous.user !== next.user || JSON.stringify(previous.history) !== JSON.stringify(next.history)) {
    renderHistory(next);
  }
}

function renderHistory(state) {
  historyList.replaceChildren();
  if (!state.user) {
    summary.textContent = '로그인하면 내 전적을 볼 수 있습니다.';
    return;
  }
  const total = state.history.length;
  const wins = state.history.filter(entry => entry.won).length;
  const rate = new Intl.NumberFormat('ko-KR', { style: 'percent', maximumFractionDigits: 1 });
  summary.textContent = total
    ? total + '전 ' + wins + '승 ' + (total - wins) + '패 · 승률 ' + rate.format(wins / total)
    : '아직 확정된 대결이 없습니다.';
  for (const entry of state.history) {
    const item = document.createElement('li');
    item.textContent = (entry.won ? '승리' : '패배') + ' · ' + entry.opponent + '님 · ' + entry.neighborhood;
    historyList.append(item);
  }
}

accountForm.addEventListener('submit', async event => {
  event.preventDefault();
  const password = document.querySelector('#password');
  const virtualPhone = document.querySelector('#virtual-phone');
  const action = event.submitter?.value || 'login';
  const data = {
    nickname: document.querySelector('#nickname').value,
    password: password.value
  };
  if (action === 'signup' || virtualPhone.value.trim()) {
    data.virtualPhone = virtualPhone.value.trim();
  }
  if (await change(action, data)) {
    password.value = '';
    virtualPhone.value = '';
  }
});
matchForm.addEventListener('submit', event => {
  event.preventDefault();
  change('queue', { neighborhood: document.querySelector('#match-neighborhood').value });
});
cancelButton.addEventListener('click', () => change('cancel'));
document.querySelector('#logout').addEventListener('click', () => change('logout'));

resultButton.addEventListener('click', () => {
  if (!current.match) return;
  resultMatchId = current.match.id;
  document.querySelector('#result-player').textContent = current.match.opponent + '님과의 대결 결과를 선택하세요.';
  showError(resultError);
  resultDialog.showModal();
});
document.querySelector('#result-form').addEventListener('submit', async event => {
  event.preventDefault();
  const ok = await change('result', { id: resultMatchId, result: event.submitter?.value }, resultError);
  if (ok && resultDialog.open) resultDialog.close();
});
document.querySelector('#result-close').addEventListener('click', () => resultDialog.close());

refresh();
setInterval(refresh, 1500);
