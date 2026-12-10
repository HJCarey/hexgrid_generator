// The login and join (invite link) pages.

const error = document.getElementById('error');
function showError(message) {
  error.textContent = message;
  error.hidden = false;
}

async function post(path, body) {
  const res = await fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Something went wrong (${res.status})`);
  return data;
}

const login = document.getElementById('login');
if (login) {
  login.addEventListener('submit', async (e) => {
    e.preventDefault();
    error.hidden = true;
    try {
      const res = await post('/api/auth/login', {
        name: document.getElementById('name').value,
        passphrase: document.getElementById('passphrase').value,
      });
      location.replace(res.go);
    } catch (err) {
      showError(err.message);
    }
  });
}

const join = document.getElementById('join');
if (join) {
  const token = location.pathname.split('/').pop();
  const welcome = document.getElementById('welcome');
  fetch(`/api/auth/invite/${encodeURIComponent(token)}`).then(async (res) => {
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      welcome.textContent = data.detail || 'This invite link does not work.';
      return;
    }
    welcome.textContent = `Welcome, ${data.name}!`;
    document.getElementById('fields').hidden = false;
    document.getElementById('passphrase').focus();
  });
  join.addEventListener('submit', async (e) => {
    e.preventDefault();
    error.hidden = true;
    const pw = document.getElementById('passphrase').value;
    if (pw !== document.getElementById('passphrase2').value) {
      showError("Those passphrases don't match.");
      return;
    }
    try {
      const res = await post('/api/auth/join', { token, passphrase: pw });
      location.replace(res.go);
    } catch (err) {
      showError(err.message);
    }
  });
}
