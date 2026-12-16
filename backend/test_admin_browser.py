"""Integração opcional com Edge headless e FastAPI em localhost."""
import os
import shutil
import socket
import subprocess
import threading
import time
from unittest.mock import patch

import uvicorn
from fastapi import Request
import test_login


# Executado apenas na cópia temporária da página.
SCRIPT = """
<script>
const realFetch = window.fetch.bind(window);
let failList = !sessionStorage.reload;
let logoutError = 0;
let loseManual = false;
window.fetch = (url, options) => {
  if (url.endsWith('/orders') && failList) {
    failList = false;
    return Promise.resolve(new Response('{}', {status: 500}));
  }
  if (url.endsWith('/logout') && logoutError) {
    return Promise.resolve(new Response('{}', {status: logoutError}));
  }
  if (loseManual && url.endsWith('/pix/manual')) {
    loseManual = false;
    return realFetch(url, options).then(() => { throw Error('conexão interrompida'); });
  }
  return realFetch(url, options);
};
window.addEventListener('load', async () => {
  const el = id => document.getElementById(id);
  const wait = async (label, condition) => {
    for (let i = 0; i < 150; i++) {
      if (condition()) return;
      await new Promise(resolve => setTimeout(resolve, 40));
    }
    throw Error(label);
  };
  const report = msg => realFetch('/result', {method:'POST',body:msg});
  const visible = id => !!el(id).getClientRects().length;
  const signIn = async (password = 'senha-de-teste') => {
    await wait('login', () => visible('login-button'));
    el('admin-user').value = 'Admin';
    el('admin-pass').value = password;
    el('login-button').click();
    await wait('autenticação', () => !el('login-button').disabled);
  };
  const loaded = () => wait('indicadores e lista', () =>
    visible('dashboard-screen') && el('total-orders').textContent === '201' &&
    el('pending-orders').textContent === '200' &&
    el('total-received').textContent.includes('42,00') &&
    el('orders-list').children.length === 25);
  try {
    if (!sessionStorage.reload) {
      await signIn();
      await wait('falha de listagem', () => visible('dashboard-screen') &&
        el('admin-message').textContent.includes('500'));
      el('refresh-button').click();
      await loaded();
      if (el('orders-list').querySelector('img') || window.injected ||
          !el('orders-list').textContent.includes('<img')) throw Error('XSS');
      el('orders-next').click();
      await wait('segunda página', () => el('orders-page').textContent === 'Página 2 de 8');
      await loaded();
      el('orders-prev').click();
      await wait('primeira página', () => el('orders-page').textContent === 'Página 1 de 8');
      sessionStorage.reload = 'yes';
      location.reload();
      return;
    }
    await loaded();
    for (logoutError of [403, 500]) {
      el('logout-button').click();
      await wait('falha logout ' + logoutError, () => visible('dashboard-screen') &&
        !el('logout-button').disabled && el('admin-message').textContent.includes(
          logoutError === 403 ? 'recusada' : '500'));
    }
    logoutError = 0;
    el('logout-button').click();
    await wait('logout com CSRF restaurado', () => visible('login-screen'));
    if ((await fetch('/api/admin/session')).status !== 401) throw Error('sessão ativa');
    await signIn();
    await loaded();
    const action = label => [...el('orders-list').querySelectorAll('button')]
      .find(button => button.textContent === label);
    const dialog = el('receipt-dialog');
    const accept = el('receipt-accept');
    const verified = el('receipt-verified');
    const openReceipt = () => {
      action('Aceitar pagamento').click();
      if (!dialog.open || verified.checked || !accept.disabled || el('bank-reference').value ||
          !el('receipt-title').textContent.includes('#') || !el('receipt-customer').textContent ||
          dialog.querySelector('img')) throw Error('estado inicial da conferência');
    };
    const approve = (ref, amount) => {
      openReceipt();
      if (!el('receipt-statement').textContent.includes(amount) ||
          !el('receipt-total').textContent.includes(amount)) throw Error('valor da conferência');
      el('bank-reference').value = ref;
      verified.click();
      if (accept.disabled) throw Error('aceitação bloqueada');
      accept.click();
    };
    const warnings = [];
    window.confirm = msg => { warnings.push(msg); return false; };
    openReceipt();
    accept.click();
    if (!dialog.open) throw Error('aceitação sem conferência');
    verified.click();
    verified.click();
    if (!accept.disabled) throw Error('desmarcar conferência');
    el('receipt-cancel').click();
    await wait('cancelar', () => !action('Aceitar pagamento').disabled);
    action('Recusar atendimento').click();
    const pending = await (await realFetch('/api/admin/orders')).json();
    if (warnings.length !== 1 || !warnings[0].includes('não cancela') ||
        !warnings[0].includes('estornos') || pending.summary.pending !== 200) throw Error('cancelamento');

    const mobile = await (await realFetch('/mobile-admin')).text();
    for (const width of [320,360,390,430]) {
      const frame = document.createElement('iframe');
      frame.width = width;
      frame.height = 568;
      frame.srcdoc = mobile;
      await new Promise(resolve => { frame.onload=resolve; document.body.append(frame); });
      const doc = frame.contentDocument;
      const find = id => doc.getElementById(id);
      await wait('pendências móveis', () => find('orders-list').querySelector('button'));
      [...find('orders-list').querySelectorAll('button')].find(b=>b.textContent==='Aceitar pagamento').click();
      const modal = find('receipt-dialog');
      if (!modal.open || modal.scrollWidth > modal.clientWidth ||
          modal.getBoundingClientRect().right > width || !find('receipt-accept').disabled)
        throw Error('janela móvel '+width);
      find('receipt-verified').click();
      if (find('receipt-accept').disabled) throw Error('marcação móvel');
      find('receipt-cancel').click();
      frame.remove();
    }
    window.confirm = () => true;
    const session = await (await realFetch('/api/admin/session')).json();
    const change = await realFetch('/api/admin/orders/' + pending.orders[0].id + '/amount', {
      method:'PATCH', headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},
      body:JSON.stringify({amount:43})
    });
    if (!change.ok) throw Error('alteração legada');
    approve(' ref-123 ', '42,00');
    await wait('valor desatualizado', () => el('admin-message').textContent.includes('Valor alterado') &&
      el('orders-list').textContent.includes('43,00'));
    if (dialog.open || el('pending-orders').textContent !== '200') throw Error('confirmação automática');
    approve(' ref-123 ', '43,00');
    await wait('aceitação', () => el('pending-orders').textContent === '199');
    action('Recusar atendimento').click();
    await wait('recusa', () => el('pending-orders').textContent === '198' &&
      el('total-orders').textContent === '200' && el('total-received').textContent.includes('85,00'));
    el('history-tab').click();
    await wait('histórico', () => el('history-list').children.length === 2 &&
      el('history-list').textContent.includes('REF-123') &&
      el('history-list').textContent.includes('Admin') && !el('history-list').querySelector('img'));
    el('pix-tab').click();
    if (!visible('pix-form')) throw Error('aba Pix');
    const enter = (id, value) => {
      el(id).value = value;
      el(id).dispatchEvent(new Event('input', {bubbles:true}));
    };
    const generate = el('generate-pix-button');
    await wait('catálogo', () => el('pix-options').children.length === 12);
    enter('pix-customer', '<img src=x> Exemplo');
    el('pix-options').querySelector('input[value="barba"]').click();
    enter('discount-type', 'percent');
    enter('discount-value', '12,50');
    await wait('prévia', () => !generate.disabled && el('pix-final').textContent.includes('10,50'));
    await realFetch('/price-change', {method:'POST'});
    generate.click();
    await wait('reconfirmação', () => !generate.disabled && generate.textContent.includes('Confirmar') &&
      el('pix-final').textContent.includes('11,37') && !visible('pix-output'));
    generate.click();
    generate.click();
    await wait('Pix serviços', () => visible('pix-qr-image') && el('pix-qr-image').naturalWidth > 0 &&
      el('pix-order-label').textContent.includes('11,37') && !el('pix-form').inert);
    if (el('pix-output').querySelector('textarea') || el('copy-pix-button')) throw Error('copia e cola');
    enter('discount-value', '10');
    if (visible('pix-output') || el('pix-qr-image').hasAttribute('src')) throw Error('QR antigo');
    enter('pix-mode', 'custom');
    enter('pix-amount', '29,90');
    await wait('prévia avulsa', () => !generate.disabled && el('pix-final').textContent.includes('29,90'));
    loseManual = true;
    generate.click();
    await wait('falha após emissão', () => el('pix-feedback').textContent.includes('pode ter sido registrada') && el('pix-feedback').textContent.includes('pendentes') && !generate.disabled);
    generate.click();
    await wait('avulso', () => visible('pix-qr-image') && el('pix-qr-image').naturalWidth > 0 &&
      !el('pix-form').inert && el('pending-orders').textContent === '200');
    el('new-manual-pix').click();
    if (el('pix-customer').value || visible('pix-output')) throw Error('nova cobrança');
    el('orders-tab').click();
    if (!el('orders-list').textContent.includes('Desconto') || el('orders-list').querySelector('img'))
      throw Error('pendentes');
    action('Recusar atendimento').click();
    await wait('recusa avulso', () => el('pending-orders').textContent === '199');
    approve('', '11,37');
    await wait('valor líquido', () => el('total-received').textContent.includes('96,37'));
    el('history-tab').click();
    await wait('desconto no histórico', () => el('history-list').textContent.includes('Desconto') &&
      el('history-list').textContent.includes('11,37') &&
      el('history-list').firstElementChild.textContent.includes('Referência bancária: Não informada') && !el('history-list').querySelector('img'));
    el('orders-tab').click();
    await realFetch('/expire', {method:'POST'});
    el('refresh-button').click();
    await wait('expiração', () => visible('login-error') &&
      el('login-error').textContent.includes('expirada') && !el('orders-list').children.length);
    for (let i = 0; i < 5; i++) {
      await signIn('errada');
      if (!el('login-error').textContent.includes('incorretos')) throw Error('401');
    }
    await signIn();
    await wait('429', () => el('login-error').textContent.includes('segundos'));
    await report('OK');
  } catch (error) { await report('FAIL ' + error.message); }
});
</script>
"""


@patch.dict(os.environ, PIX_KEY="teste@example.com", PIX_RECEIVER_NAME="Teste",
            PIX_RECEIVER_CITY="Salvador")
def run():
    fixture = test_login.LoginTests
    fixture.setUpClass()
    try:
        module = fixture.module
        module.COOKIE_SECURE = False
        root = module.PROJECT_DIR
        source = test_login.Path(__file__).resolve().parents[1]
        for filename in ("css/admin.css", "js/admin.js"):
            shutil.copyfile(source / filename, root / filename)
        html = (source / "admin.html").read_text(encoding="utf8")
        html = html[:html.index('<link rel="preconnect"')] + html[html.index('<link rel="stylesheet" href="css/'):]
        (root / "admin.html").write_text(html.replace("</body>", SCRIPT + "</body>"), encoding="utf8")
        with module.database() as db:
            db.execute("INSERT INTO admins(username,password_hash) VALUES (%s,%s)",
                       ("Admin", fixture.password_hash))
            db.cursor().executemany("INSERT INTO orders(customer_name,total_cents,status,created_at,paid_at,confirmed_by) VALUES (%s,%s,%s,%s,%s,%s)",
                           [('<img src=x onerror="window.injected=true">', 4200,
                             "PENDING" if i else "PAID", module.now_text(),
                             None if i else module.now_text(), None if i else "Admin") for i in range(201)])
        from fastapi.responses import HTMLResponse

        @module.app.get("/mobile-admin")
        def mobile():
            return HTMLResponse(html)

        done = threading.Event()
        results = []

        @module.app.post("/result")
        async def report(request: Request):
            results.append((await request.body()).decode())
            done.set()

        @module.app.post("/price-change")
        def price_change():
            module.CATALOG["barba"]["price_cents"] = 1300

        @module.app.post("/expire")
        def expire():
            with module.database() as db:
                db.execute("UPDATE login_sessions SET expires_at = %s", ("2000-01-01T00:00:00+00:00",))

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            server = uvicorn.Server(uvicorn.Config(module.app, log_level="warning", proxy_headers=False))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            edge = os.environ.get("EDGE_BIN", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
            process = subprocess.Popen([edge, "--headless=new", "--no-first-run",
                "--disable-background-networking", "--disable-extensions",
                f"--user-data-dir={root / 'profile'}",
                f"http://127.0.0.1:{sock.getsockname()[1]}/admin.html"],
                creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                for _ in range(130):
                    if done.wait(.5) or process.poll() is not None:
                        break
                if results != ["OK"]:
                    raise AssertionError(results or f"Edge sem resposta, código {process.poll()}")
                print("OK: Pix manual, desconto, reconfirmação, histórico, login, erro de lista, indicadores, XSS, restauração, CSRF, logout, expiração, 401/403/429/500")
            finally:
                try:
                    test_login.stop_edge(process)
                finally:
                    server.should_exit = True
                    thread.join(timeout=10)
    finally:
        fixture.doClassCleanups()


if __name__ == "__main__":
    run()
