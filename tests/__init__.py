"""The store's tests; none of them reads the real utils checkout."""

import os

os.environ["APP_STORE_LOOKS"] = "/nonexistent/component_styles.py"
