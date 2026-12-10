# Generated calculator

Extract the ZIP into a new empty directory and run the commands there.
Choose one transport and your shell below.
Each block stops if the image build fails, so an older image is not started.

HTTP, PowerShell 7.6:

```powershell
$ErrorActionPreference = 'Stop'
docker build -t generated-calculator .
if ($LASTEXITCODE -ne 0) { throw 'Calculator image build failed' }
docker run --rm -p 127.0.0.1:8088:8080 generated-calculator
if ($LASTEXITCODE -ne 0) { throw 'Calculator HTTP failed' }
```

HTTP, Bash:

```bash
docker build -t generated-calculator . && \
docker run --rm -p 127.0.0.1:8088:8080 generated-calculator
```

MCP endpoint: `http://127.0.0.1:8088/mcp`.

stdio, PowerShell 7.6:

```powershell
$ErrorActionPreference = 'Stop'
docker build -t generated-calculator .
if ($LASTEXITCODE -ne 0) { throw 'Calculator image build failed' }
docker run --rm -i --network none generated-calculator --transport stdio
if ($LASTEXITCODE -ne 0) { throw 'Calculator stdio failed' }
```

stdio, Bash:

```bash
docker build -t generated-calculator . && \
docker run --rm -i --network none generated-calculator --transport stdio
```

Call `get_calculator_spec`, then a declared method with `{"inputs": {...}}`.
The method examples are in `calculator.json`. Units and assumptions belong to the
calculator specification. Invalid inputs and outputs produce MCP errors.
In stdio mode, anything the handler prints to stdout goes to stderr instead.

The initial build downloads dependencies. Models are already in `models/`;
their original download links are not required at runtime. `verification.json`
records smoke checks; it does not certify the scientific validity of the method.
