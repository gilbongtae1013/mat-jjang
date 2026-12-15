const form = document.querySelector('#task-form');
const nameInput = document.querySelector('#task-title');
const regionInput = document.querySelector('#match-region');
const list = document.querySelector('#task-list');
const emptyState = document.querySelector('#empty-state');
const count = document.querySelector('#task-count');
const applicants = [];
let nextId = 1;

// 같은 지역에서 기다리는 두 사람을 연결합니다.
function findMatches() {
  for (const person of applicants) {
    if (person.partnerId || person.done) continue;
    const partner = applicants.find((other) =>
      other.id !== person.id && !other.partnerId && !other.done && other.region === person.region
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

    const completeButton = document.createElement('button');
    completeButton.type = 'button';
    completeButton.className = 'complete-button';
    completeButton.textContent = '✓';
    completeButton.dataset.action = 'complete';
    completeButton.dataset.id = person.id;
    completeButton.setAttribute('aria-label', `${person.name} 완료 표시`);
    completeButton.setAttribute('aria-pressed', String(person.done));

    const details = document.createElement('span');
    details.className = 'task-title';
    const name = document.createElement('strong');
    name.textContent = person.name;
    const status = document.createElement('small');
    status.className = 'match-status';
    status.textContent = person.done ? '완료' : partner ? `${person.region} · ${partner.name}님과 매칭됨` : `${person.region} · 상대 기다리는 중`;
    details.append(name, status);

    const deleteButton = document.createElement('button');
    deleteButton.type = 'button';
    deleteButton.className = 'delete-button';
    deleteButton.textContent = '삭제';
    deleteButton.dataset.action = 'delete';
    deleteButton.dataset.id = person.id;
    deleteButton.setAttribute('aria-label', `${person.name} 신청 삭제`);
    item.append(completeButton, details, deleteButton);
    list.append(item);
  }
}

// 신청을 추가하면 바로 매칭을 확인합니다.
form.addEventListener('submit', (event) => {
  event.preventDefault();
  applicants.push({ id: nextId++, name: nameInput.value, region: regionInput.value, partnerId: null, done: false });
  nameInput.value = '';
  nameInput.focus();
  findMatches();
  render();
});

// 완료 표시와 삭제는 선택한 신청자에게만 적용합니다.
list.addEventListener('click', (event) => {
  const button = event.target.closest('button[data-action]');
  if (!button) return;
  const person = applicants.find((entry) => entry.id === Number(button.dataset.id));
  if (!person) return;
  if (button.dataset.action === 'complete') {
    person.done = !person.done;
  } else {
    const partner = applicants.find((entry) => entry.id === person.partnerId);
    if (partner) partner.partnerId = null;
    applicants.splice(applicants.indexOf(person), 1);
    findMatches();
  }
  render();
});
