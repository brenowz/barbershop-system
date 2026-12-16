"""Testes de catálogo e carrinho. Use --browser para incluir o Edge."""
import json
from uuid import uuid4
from unittest.mock import patch
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request as HttpRequest, urlopen

import uvicorn
from fastapi import Request
import test_login


def check_api(url, module):
    with module.database() as db:
        db.execute("INSERT INTO orders(customer_name,total_cents,status,created_at) VALUES (%s,%s,%s,%s)",
                   ("Legado", 1234, "NEEDS_REVIEW", module.now_text()))
    test_login.remigrate()
    with urlopen(url + "/api/catalog") as response:
        catalog = json.load(response)
    prices = {item["id"]: item["price_cents"] for item in catalog}
    assert list(prices.values()) == [2500, 3500, 3000, 1200, 800, 800, 700, 1500, 8000, 9000, 3500, 3700]
    assert all(item["variable"] is False and item["price"] == item["price_cents"] / 100 for item in catalog)
    payload = dict(customer_name="Teste", service_ids=list(prices), expected_prices_cents=prices)

    def send(body, expected):
        request = HttpRequest(url + "/api/orders", json.dumps(body).encode(),
                              {"Content-Type": "application/json", "Idempotency-Key": str(uuid4())})
        try:
            response = urlopen(request)
        except HTTPError as error:
            response = error
        with response:
            assert response.status == expected, (response.status, expected)
            return json.load(response)

    send(dict(payload, service_ids=["invalido"]), 422)
    send(dict(payload, service_ids=["barba", "barba"]), 422)
    send(dict(payload, total_cents=1), 422)
    send(dict(payload, discount=20), 422)
    send(dict(payload, expected_prices_cents=dict(prices, barba=1)), 409)
    send(dict(payload, expected_prices_cents=dict(prices, barba=1000, pezinho=900)), 409)
    send(dict(customer_name="Teste", service_ids=["barba"]), 422)
    order = send(payload, 201)
    assert order["status"] == "PENDING" and order["total_cents"] == sum(prices.values())
    assert order["pix_qr_data_url"].startswith("data:image/png;base64,")
    with module.database() as db:
        txid = db.execute("SELECT txid FROM public_pix WHERE order_id=%s", (order["id"],)).fetchone()["txid"]
        assert order["pix_copy_paste"] == module.pix.payload(sum(prices.values()), txid)
        rows = db.execute("SELECT status,total_cents FROM orders ORDER BY id").fetchall()
        assert [tuple(row.values()) for row in rows] == [("NEEDS_REVIEW", 1234), ("PENDING", sum(prices.values()))]
        assert {r["service_id"]: r["price_cents"] for r in db.execute("SELECT service_id,price_cents FROM order_items")} == prices
    print("OK: catálogo, preços, validações, divergência, totais, PENDING e legado")


SCRIPT = """
<script>
const original = window.fetch.bind(window);
let requests = 0;
let lastOrder;
let copied;
Object.defineProperty(navigator, "clipboard", {value: {
  async writeText(value) { copied = value; }
}});
window.fetch = async (url, options) => {
  if (url === '/api/catalog' && sessionStorage.stage === 'offline')
    return new Response('{}', {status:503});
  if (url === '/api/orders') {
    requests++;
    const response = await original(url, options);
    if (response.ok) lastOrder = await response.clone().json();
    if (sessionStorage.stage === 'restored' && requests === 2) {
      sessionStorage.lostKey = options.headers['Idempotency-Key'];
      throw Error('resposta perdida');
    }
    return response;
  }
  return original(url, options);
};
window.addEventListener('load', async () => {
  const el = id => document.getElementById(id);
  const check = (ok, msg) => { if (!ok) throw Error(msg); };
  const wait = async fn => {
    for(let i=0;i<150;i++){
      if(fn()) return;
      await new Promise(r=>setTimeout(r,40));
    }
    throw Error('tempo esgotado: '+fn);
  };
  const button = el('btn-generate-pix');
  const total = () => el('cart-total').textContent;
  const result = el('payment-result');
  const input = id => document.querySelector('#cart-items input[value="'+id+'"]');
  try {
    if (!sessionStorage.stage) {
      const track = el('portfolio-carousel');
      const photos = [...track.querySelectorAll('img')].map(img=>img.src.split('/').pop());
      check(photos.join() === [2,3,5,6,7,8,9,10,11,12].map(n=>'carrossel-'+n+'.webp').join() &&
        el('carousel-total').textContent === '10', 'ordem do carrossel');
      check(!el('carousel-rotation') && document.querySelectorAll('.carousel-buttons button').length===2,
        'controles manuais');
      const still = async () => {
        const position = track.scrollLeft;
        await new Promise(resolve=>setTimeout(resolve,5500));
        check(track.scrollLeft===position, 'avanço automático');
      };
      await still();
      el('carousel-next').click();
      await wait(()=>el('carousel-current').textContent==='02');
      await new Promise(resolve=>setTimeout(resolve,700));
      await still();
      el('carousel-prev').click();
      await wait(()=>track.scrollLeft < 2 && el('carousel-current').textContent==='01');
      track.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}));
      await wait(()=>el('carousel-current').textContent==='02');
    }
    el('header-cart').click();
    if (sessionStorage.stage === 'offline') {
      await wait(()=>el('cart-notice').textContent.includes('indisponíveis'));
      button.click();
      check(button.disabled && !requests && !input('barba') && total()==='—','indisponível');
      await original('/result',{method:'POST',body:'OK'});
      return;
    }
    await wait(()=>!button.disabled && input('barba'));
    const catalog = await (await original('/api/catalog')).json();
    const money = n => (n/100).toLocaleString('pt-BR',{style:'currency',currency:'BRL'});
    for(const item of catalog){
      const label = input(item.id).parentElement;
      check(label.textContent.includes(item.name) && label.textContent.includes(money(item.price_cents)),item.id);
    }
    if (!sessionStorage.stage) {
      input('barba').click();
      input('corte-maquina').click();
      check(total()===money(3700),'soma');
      input('barba').click();
      check(total()===money(2500),'remoção');
      input('barba').click();
      sessionStorage.stage='restored';
      location.reload();
      return;
    }
    if (sessionStorage.stage === 'recover') {
      check(button.textContent === 'Recuperar atendimento' && el('customer-name').value === 'Cliente', 'retomar');
      button.click();
      await wait(()=>button.hidden && result.querySelector('img')?.naturalWidth > 0);
      check(requests===1 && lastOrder.id===3 && result.textContent.includes(money(3750)) &&
        JSON.parse(sessionStorage.getItem('mauro-public-checkout')).key === sessionStorage.lostKey, 'idempotência');
      const copy = result.querySelector('button');
      check(copy.textContent === 'Copiar código Pix' && !el('new-checkout').hidden, 'botões');
      copy.click();
      await wait(()=>copy.textContent === 'Código Pix copiado!');
      check(copied === lastOrder.pix_copy_paste, 'código completo');
      await wait(()=>copy.textContent === 'Copiar código Pix');
      navigator.clipboard.writeText = async () => { throw Error('bloqueado'); };
      copy.click();
      const field = result.querySelector('textarea');
      await wait(()=>!field.hidden);
      check(field.value === copied && field.selectionEnd === copied.length, 'cópia manual');
      for (const width of [320, 360, 390, 430]) {
        const frame = document.createElement('iframe');
        frame.width = width;
        frame.height = 640;
        frame.style.border = '0';
        // srcdoc usa o HTML isolado sem desativar X-Frame-Options no servidor.
        frame.srcdoc = await (await original('/mobile')).text();
        await new Promise(resolve=>{ frame.onload=resolve; document.body.append(frame); });
        const w = frame.contentWindow;
        const doc = w.document;
        doc.querySelector('#carousel-next').click();
        await wait(()=>doc.querySelector('#carousel-current').textContent==='02');
        doc.querySelector('#carousel-prev').click();
        await wait(()=>doc.querySelector('#carousel-current').textContent==='01');
        doc.querySelector('#header-cart').click();
        await wait(()=>doc.querySelector('#cart-items input'));
        const dialog = doc.querySelector('#cart-dialog');
        check(w.innerWidth === width && dialog.scrollWidth <= width, 'carrinho '+width);
        w.showPaymentResult(lastOrder);
        const img = doc.querySelector('#payment-result img');
        await wait(()=>img.naturalWidth > 0);
        const bounds = img.getBoundingClientRect();
        check(bounds.width >= 200 && bounds.right <= width && bounds.left >= 0 &&
          dialog.scrollWidth <= width && doc.querySelector('.cart-footer').scrollWidth <= width, 'QR '+width);
        const next = doc.querySelector('#new-checkout');
        next.scrollIntoView({block:'end',behavior:'instant'});
        check(next.getBoundingClientRect().bottom <= 641, 'rolagem '+width);
        w.showPaymentResult({...lastOrder, pix_copy_paste:null});
        check(doc.querySelector('#payment-result img') && !doc.querySelector('#payment-result button') &&
          doc.querySelector('#payment-result').textContent.includes('não está disponível'), 'legado');
        frame.remove();
      }
      input('barba').click();
      check(result.hidden && !result.textContent && total()===money(2500) && !button.hidden, 'resultado antigo');
      input('barba').click();
      button.click();
      await wait(()=>button.hidden && lastOrder.id===3);
      el('new-checkout').click();
      check(!el('customer-name').value && result.hidden && !result.children.length &&
        button.textContent==='Gerar Pix' && !sessionStorage.getItem('mauro-public-checkout'), 'novo');
      el('customer-name').value='Cliente';
      button.click();
      await wait(()=>button.hidden && lastOrder.id===4);
      sessionStorage.stage='offline';
      location.reload();
      return;
    }
    check(input('barba').checked && input('corte-maquina').checked && total()===money(3700),'restauração');
    await original('/change-price',{method:'POST'});
    el('customer-name').value='Cliente';
    button.click();
    button.click();
    await wait(()=>!button.disabled && result.textContent.includes('mudaram'));
    check(requests===1 && total()===money(3750),'divergência');
    button.click();
    button.click();
    check(button.disabled && button.textContent === 'Gerando Pix...', 'processamento');
    await wait(()=>!button.disabled && result.textContent.includes('pode já ter sido criada'));
    check(requests===2 && button.textContent==='Recuperar atendimento', 'recuperação');
    sessionStorage.stage='recover';
    location.reload();
  } catch(error) {await original('/result',{method:'POST',body:error.message});}
});
</script>
"""


def check_browser(url, module):
    root = module.PROJECT_DIR
    source = Path(__file__).resolve().parents[1]
    for filename in ("css/style.css", "js/script.js", "js/payments.js"):
        shutil.copyfile(source / filename, root / filename)
    shutil.copytree(source / "imgs" / "carrossel", root / "imgs" / "carrossel")
    html = (source / "index.html").read_text(encoding="utf8")
    html = html[:html.index("<!-- Fontes -->")] + html[html.index("<!-- CSS"):]
    (root / "index.html").write_text(html.replace("</body>", SCRIPT + "</body>"), encoding="utf8")
    from fastapi.responses import HTMLResponse

    @module.app.get("/mobile")
    def mobile():
        return HTMLResponse(html)

    done = threading.Event()
    results = []

    @module.app.post("/change-price")
    def change_price():
        module.CATALOG["barba"]["price_cents"] += 50

    @module.app.post("/result")
    async def report(request: Request):
        results.append((await request.body()).decode())
        done.set()

    edge = os.environ.get("EDGE_BIN", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    process = subprocess.Popen([edge, "--headless=new", "--no-first-run",
        "--disable-background-networking", "--disable-extensions",
        f"--user-data-dir={root / 'profile'}", url + "/"],
        creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        assert done.wait(65) and results == ["OK"], results
        with module.database() as db:
            assert db.execute("SELECT COUNT(*) FROM orders").fetchone()["count"] == 4
            assert db.execute("SELECT total_cents FROM orders WHERE customer_name = %s", ("Cliente",)).fetchone()["total_cents"] == 3750
        print("OK: Edge, catálogo, carrossel, recuperação, cópia, novo atendimento, 320/360/390/430 px e indisponibilidade")
    finally:
        test_login.stop_edge(process)


@patch.dict(os.environ, PIX_KEY="teste@example.com", PIX_RECEIVER_NAME="João Exemplo",
            PIX_RECEIVER_CITY="Salvador")
def run():
    fixture = test_login.LoginTests
    fixture.setUpClass()
    try:
        module = fixture.module
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{sock.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(module.app, log_level="warning", proxy_headers=False))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(.05)
                check_api(url, module)
                if "--browser" in sys.argv:
                    check_browser(url, module)
            finally:
                server.should_exit = True
                thread.join(timeout=5)
    finally:
        fixture.doClassCleanups()


if __name__ == "__main__":
    run()
