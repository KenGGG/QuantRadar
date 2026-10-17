# Third-party dependencies

## Microsoft RD-Agent and Qlib research adapters

`backend/quantradar2/pattern_research/contracts.py` adapts Hypothesis,
ExperimentFeedback and the single-parent trace behavior from microsoft/RD-Agent
commit `484776c211e4fbbeef03e0ec00d6bbee7362a4f4`, `rdagent/core/proposal.py`.
Research stage ordering follows `rdagent/components/workflow/rd_loop.py`.
`pattern_research/features.py` adapts Alpha158 formulas from microsoft/qlib
commit `54355232463878d2eebb91fe0ee5fa7fa1f5976c`, `qlib/contrib/data/loader.py`.
The development numerical reference is pyqlib 0.9.7, isolated without platform
dependencies. Both upstream projects use this license:

MIT License

Copyright (c) Microsoft Corporation.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

STUMPY 1.14.1 (BSD-3-Clause) and Optuna 5.0.0 (MIT) are direct runtime
dependencies; retain their installed distribution licenses. FreqAI is design
reference only; no Freqtrade source is copied or installed.

QuantRadar2 uses the externally installed BulletTrade source at D:/Projects/BulletTrade; the engine is not vendored or modified here. Its version/source identity is recorded in G0/G2 acceptance artifacts. Retain upstream licenses in the external installation.

Frontend dependencies (React, Ant Design, Monaco, Vite and others) remain identified in frontend/package.json and package-lock.json; their license files remain in installed packages. Python application dependencies are declared in pyproject.toml; requirements.lock is the accepted local environment snapshot, including BulletTrade transitive dependencies.

Old DataHub adaptations have been removed; their former notices no longer describe code distributed by this project. Previous files remain recoverable in Git history.
