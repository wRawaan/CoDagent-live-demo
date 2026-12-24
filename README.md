# Live demo

A website where anyone can play both sides of the Smart COD Assistant: place a cash-on-delivery order as a customer (left), then act
as the shop (right): see why the algorithm chose a discount, approve it, and watch the order turn prepaid.

**It runs entirely in the visitor's browser.** The Python engine (the same `app/` modules the backend uses) is executed by
[Pyodide](https://pyodide.org) (Python compiled to WebAssembly). There is no server, no database and no AI model to host, every visitor
has a private sandbox and clock, and nothing they do can affect anyone else or cost you anything.

| Real (same code as the backend) | Simulated | Switched off |
|---|---|---|
| risk score, discount limits, offer lifecycle, approval rules, COD confirmation conversation, money safety rules, the shop console | WhatsApp, the payment provider, the passage of time (+1h buttons) | the language model that reads free-text questions: typed words are matched by rules instead |

## Build and test locally

```powershell
python -m scripts.build_live_demo                         # writes live_demo/dist/
python -m http.server 8080 --directory live_demo/dist     # open http://localhost:8080  (not file://)
```

The first load downloads the Python runtime (about 10 MB) from the jsDelivr CDN, so you need an internet connection.
