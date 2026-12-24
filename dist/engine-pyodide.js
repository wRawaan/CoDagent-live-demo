/* Runs the Python engine inside the visitor's browser with Pyodide (Python compiled to WebAssembly).
   The runtime comes from the jsDelivr CDN; change PYODIDE_BASE to host it yourself (see README). */
const PYODIDE_BASE = 'https://cdn.jsdelivr.net/pyodide/v0.27.7/full/';

function loadScript(url) {
  return new Promise((resolve, reject) => {
    const tag = document.createElement('script');
    tag.src = url; tag.onload = resolve;
    tag.onerror = () => reject(new Error('Could not download the Python runtime. Check your connection and reload.'));
    document.head.append(tag);
  });
}

async function createEngine(onProgress) {
  onProgress('Downloading the Python runtime…');
  await loadScript(PYODIDE_BASE + 'pyodide.js');
  onProgress('Starting Python…');
  const pyodide = await loadPyodide({ indexURL: PYODIDE_BASE });
  onProgress('Loading the engine…');
  const response = await fetch('engine-files.json');
  if (!response.ok) throw new Error('engine-files.json is missing: run the build script and upload the dist folder.');
  const files = await response.json();
  for (const [path, text] of Object.entries(files)) {
    const full = '/engine/' + path;
    pyodide.FS.mkdirTree(full.substring(0, full.lastIndexOf('/')));
    pyodide.FS.writeFile(full, text);
  }
  pyodide.runPython("import sys; sys.path.insert(0, '/engine')");
  const module = pyodide.pyimport('demo_engine');
  return {
    call: async (op, args) => {
      const out = JSON.parse(module.handle(JSON.stringify({ op, ...(args || {}) })));
      if (out.error) throw new Error(out.error);
      return out;
    },
  };
}
