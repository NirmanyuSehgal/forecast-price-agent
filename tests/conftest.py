from __future__ import annotations

import os
import tempfile

# Keep MLflow artifacts/logs out of the project tree during tests.
_tmp = tempfile.mkdtemp(prefix="fpa-mlflow-")
os.environ.setdefault("MLFLOW_TRACKING_URI", f"sqlite:///{os.path.join(_tmp, 'mlflow.db')}")
os.environ.setdefault("MLFLOW_EXPERIMENT", "fpa-test")
