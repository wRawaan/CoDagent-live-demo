"""Build the live demo: a folder of static files you can upload to any static host (GitHub Pages, Netlify, Cloudflare Pages...).

    python -m scripts.build_live_demo            # writes live_demo/dist/

The demo runs the SAME Python modules as the backend, inside the visitor's browser (Pyodide). Only the files that need no database,
no web framework and no AI model are bundled; three small modules whose real versions need pydantic or SQLModel are replaced by the
stand-ins in live_demo/stubs (a test checks that the stand-ins agree with the real ones)."""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# copied as they are from app/
MODULES = [
    "app/services/risk.py", "app/services/eligibility.py", "app/services/discount.py", "app/services/orders.py", "app/services/address.py",
    "app/flow/cod.py", "app/flow/render.py", "app/flow/service.py",
    "app/negotiator/decision.py", "app/negotiator/offer.py", "app/negotiator/render.py", "app/negotiator/routing.py", "app/negotiator/service.py",
    "app/shop/views.py",
]
PACKAGES = ["app", "app/services", "app/agent", "app/flow", "app/negotiator", "app/shop"]          # empty __init__.py files
STUBS = {"app/config.py": "live_demo/stubs/config.py", "app/models.py": "live_demo/stubs/models.py", "app/agent/replies.py": "live_demo/stubs/replies.py"}
ENGINE = {"demo_engine.py": "live_demo/engine/demo_engine.py"}
WEB = ["index.html", "app.js", "engine-pyodide.js"]

CONSOLE_SHIM = """<script>
/* LIVE DEMO: this console talks to the Python engine running in the parent page instead of to a server. */
(() => {
  sessionStorage.setItem('shopKey', 'live-demo');
  const style = document.createElement('style'); style.textContent = 'header.top { display: none; } main { padding-top: 14px; }'; document.head.append(style);
  window.fetch = async (path, options = {}) => {
    const json = (body, status) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    if (path.startsWith('/demo/')) return json({}, 404);
    const out = await parent.__liveDemo.api((options.method || 'GET').toUpperCase(), path, options.body ? JSON.parse(options.body) : {});
    return json(out.body, out.status);
  };
})();
</script>
"""


def bundle_files(root: Path) -> dict:
    files = {f"{package}/__init__.py": "" for package in PACKAGES}
    for relative in MODULES:
        files[relative] = (root / relative).read_text(encoding="utf-8")
    for target, source in {**STUBS, **ENGINE}.items():
        files[target] = (root / source).read_text(encoding="utf-8")
    return files


def console_page(root: Path) -> str:
    sys.path.insert(0, str(root))
    try:
        from app.shop.page import PAGE
    finally:
        sys.path.remove(str(root))
    anchor = "<script>\nconst $ ="
    if anchor not in PAGE:
        raise RuntimeError("app/shop/page.py changed shape: the console shim could not be inserted")
    return PAGE.replace(anchor, CONSOLE_SHIM + anchor, 1).replace("<title>Shop console</title>", "<title>Shop console (live demo)</title>", 1)


def build(root: Path = ROOT, out: Path | None = None) -> Path:
    out = out or root / "live_demo" / "dist"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / "engine-files.json").write_text(json.dumps(bundle_files(root), ensure_ascii=False), encoding="utf-8")
    (out / "console.html").write_text(console_page(root), encoding="utf-8")
    for name in WEB:
        shutil.copy(root / "live_demo" / "web" / name, out / name)
    return out


if __name__ == "__main__":
    folder = build()
    print(f"Built {folder}  ({sum(f.stat().st_size for f in folder.iterdir()) // 1024} KB). Upload everything in it to a static host.")
