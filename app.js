const form = document.querySelector('#task-form');
const nameInput = document.querySelector('#task-title');
const nameError = document.querySelector('#name-error');
const neighborhoodInput = document.querySelector('#match-neighborhood');
const neighborhoodError = document.querySelector('#neighborhood-error');
const list = document.querySelector('#task-list');
const emptyState = document.querySelector('#empty-state');
const count = document.querySelector('#task-count');
const resultDialog = document.querySelector('#result-dialog');
const resultForm = document.querySelector('#result-form');
const resultPlayer = document.querySelector('#result-player');
const resultError = document.querySelector('#result-error');
const recordPlayer = document.querySelector('#record-player');
const recordSummary = document.querySelector('#record-summary');
const recordHistory = document.querySelector('#record-history');
const applicants = [];
const records = [];
let nextId = 1;
let reportingId = null;

// 같은 동네 이름을 입력한 참가자를 가상 대결에 연결합니다.
function findMatches() {
  for (const person of applicants) {
    if (person.partnerId || person.done) continue;
    const partner = applicants.find((other) =>
      other.id !== person.id && !other.partnerId && !other.done &&
      other.neighborhood === person.neighborhood
    );
    if (partner) {
      person.partnerId = partner.id;
      partner.partnerId = person.id;
    }
  }
}

// 신청자와 매칭 상태를 화면에 다시 그립니다.
function render() {
  list.replaceChildren();
  count.textContent = `${applicants.length}명`;
  emptyState.hidden = applicants.length > 0;
  for (const person of applicants) {
    const partner = applicants.find((other) => other.id === person.partnerId);
    const item = document.createElement('li');
    item.className = `task-item${person.done ? ' done' : ''}`;

    const details = document.createElement('span');
    details.className = 'task-title';
    const name = document.createElement('strong');
    name.textContent = person.name;
    const status = document.createElement('small');
    status.className = 'match-status';
    if (person.done) {
      status.textContent = person.outcome === 'win' ? '결과 확정 · 승리' : '결과 확정 · 패배';
    } else if (partner) {
      const progress = person.outcome ? '상대의 결과를 기다리는 중' : '결과 입력 가능';
      status.textContent = `${partner.name}님과 매칭됨 · ${progress}`;
    } else {
      status.textContent = `${person.neighborhood} · 상대 기다리는 중`;
    }
    details.append(name, status);
    item.append(details);

    if (partner && !person.done) {
      const resultButton = document.createElement('button');
      resultButton.type = 'button';
      resultButton.className = 'result-button';
      resultButton.dataset.action = 'result';
      resultButton.dataset.id = person.id;
      resultButton.textContent = person.outcome ? '결과 수정' : '결과 입력';
      resultButton.setAttribute('aria-label', `${person.name} ${resultButton.textContent}`);
      item.append(resultButton);
    }

    const deleteButton = document.createElement('button');
    deleteButton.type = 'button';
    deleteButton.className = 'delete-button';
    deleteButton.textContent = '삭제';
    deleteButton.dataset.action = 'delete';
    deleteButton.dataset.id = person.id;
    deleteButton.setAttribute('aria-label', `${person.name} 신청 삭제`);
    item.append(deleteButton);
    list.append(item);
  }
}

// 신청을 추가하면 바로 매칭을 확인합니다.
form.addEventListener('submit', (event) => {
  event.preventDefault();
  const name = nameInput.value.trim();
  const alreadyWaiting = applicants.some((person) => person.name === name && !person.done);
  if (!name || alreadyWaiting) {
    nameError.textContent = name ? '이 별명으로 진행 중인 신청이 있소.' : '별명을 입력해 주세요.';
    nameError.hidden = false;
    nameInput.setAttribute('aria-invalid', 'true');
    nameInput.focus();
    return;
  }
  nameError.hidden = true;
  nameInput.removeAttribute('aria-invalid');
  const neighborhood = neighborhoodInput.value.normalize('NFC').trim().replace(/\s+/g, ' ');
  if (!neighborhood) {
    neighborhoodError.hidden = false;
    neighborhoodInput.setAttribute('aria-invalid', 'true');
    neighborhoodInput.focus();
    return;
  }
  neighborhoodError.hidden = true;
  neighborhoodInput.removeAttribute('aria-invalid');
  applicants.push({
    id: nextId++, name, neighborhood, partnerId: null, outcome: null, done: false
  });
  nameInput.value = '';
  nameInput.focus();
  findMatches();
  render();
});

// 별명을 다시 입력하면 오류 안내를 지웁니다.
nameInput.addEventListener('input', () => {
  nameError.hidden = true;
  nameInput.removeAttribute('aria-invalid');
});

neighborhoodInput.addEventListener('input', () => {
  neighborhoodError.hidden = true;
  neighborhoodInput.removeAttribute('aria-invalid');
});

// 결과 입력 화면을 열거나 선택한 신청을 삭제합니다.
list.addEventListener('click', (event) => {
  const button = event.target.closest('button[data-action]');
  if (!button) return;
  const person = applicants.find((entry) => entry.id === Number(button.dataset.id));
  if (!person) return;
  const partner = applicants.find((entry) => entry.id === person.partnerId);
  if (button.dataset.action === 'result' && partner && !person.done) {
    reportingId = person.id;
    resultPlayer.textContent = `${person.name}님, ${partner.name}님과의 가상 대결 결과를 선택하시오.`;
    resultError.hidden = true;
    resultDialog.showModal();
    return;
  }
  if (button.dataset.action !== 'delete') return;
  if (partner) {
    partner.partnerId = null;
    if (!partner.done) partner.outcome = null;
  }
  applicants.splice(applicants.indexOf(person), 1);
  findMatches();
  render();
});

// 한 명은 승리, 다른 한 명은 패배를 제출하면 전적에 한 번 기록합니다.
resultForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const outcome = event.submitter?.value;
  const person = applicants.find((entry) => entry.id === reportingId);
  const partner = applicants.find((entry) => entry.id === person?.partnerId);
  if (!person || !partner || person.done || !['win', 'loss'].includes(outcome)) return;

  if (partner.outcome === outcome) {
    resultError.textContent = '두 참가자가 같은 결과를 선택했소. 결과를 다시 확인해 주시오.';
    resultError.hidden = false;
    return;
  }

  person.outcome = outcome;
  if (partner.outcome) {
    person.done = true;
    partner.done = true;
    records.push({
      winner: outcome === 'win' ? person.name : partner.name,
      loser: outcome === 'loss' ? person.name : partner.name,
      neighborhood: person.neighborhood
    });
    renderRecords(person.name);
  }
  resultDialog.close();
  render();
  const nextButton = [...list.querySelectorAll('.result-button')].find((button) =>
    Number(button.dataset.id) === (person.outcome && !person.done ? partner.id : person.id)
  );
  if (nextButton) nextButton.focus();
  else recordPlayer.focus();
});

document.querySelector('#result-close').addEventListener('click', () => resultDialog.close());
recordPlayer.addEventListener('change', () => renderRecords(recordPlayer.value));

// 별명별로 승패 합계와 최근 대결 기록을 보여 줍니다.
function renderRecords(name) {
  const names = new Set(records.flatMap(({ winner, loser }) => [winner, loser]));
  recordPlayer.replaceChildren(...[...names].map((player) => new Option(player, player)));
  recordPlayer.value = name;
  recordPlayer.hidden = false;
  recordPlayer.labels[0].hidden = false;

  const history = records.filter(({ winner, loser }) => winner === name || loser === name);
  const wins = history.filter(({ winner }) => winner === name).length;
  const rate = new Intl.NumberFormat('ko-KR', { style: 'percent', maximumFractionDigits: 1 })
    .format(wins / history.length);
  recordSummary.textContent = `${history.length}전 ${wins}승 ${history.length - wins}패 · 승률 ${rate}`;
  recordHistory.replaceChildren(...history.reverse().map(({ winner, loser, neighborhood }) => {
    const item = document.createElement('li');
    const won = winner === name;
    item.textContent = `${won ? '승리' : '패배'} · ${won ? loser : winner}님 · ${neighborhood}`;
    return item;
  }));
}
