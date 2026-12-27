"""Smoke test do dashboard com um 'streamlit' falso (detecta erros de código, não de layout)."""
import importlib
import sys
import unittest
from unittest import mock

from bootstrap import AppContext
from database.db import Database
from modules.demo import seed_demo
from modules.gmail_client import SimulatedGmail
from modules.outreach import Outreach
from modules.profile import load_profile
from tests.helpers import TEST_PROFILE, make_settings


class _Noop:
    def __call__(self, *a, **k): return _Noop()
    def __getattr__(self, n): return _Noop()
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def __iter__(self): return iter(())


class FakeSt:
    def __init__(self):
        self.session_state = {}
        self.sidebar = self
        self.column_config = _Noop()

    def columns(self, spec, **k):
        n = spec if isinstance(spec, int) else len(spec)
        return [Container() for _ in range(n)]

    def tabs(self, labels): return [Container() for _ in labels]
    def expander(self, *a, **k): return Container()
    def form(self, *a, **k): return Container()
    def button(self, *a, **k): return False
    def checkbox(self, label, value=False, **k): return value
    def form_submit_button(self, *a, **k): return False
    def selectbox(self, label, options, index=0, **k):
        options = list(options)
        return options[index] if options else None
    def multiselect(self, *a, **k): return []
    def text_input(self, label, value="", **k): return value
    def text_area(self, label, value="", **k): return value
    def slider(self, label, min_value=0, max_value=100, value=0, **k): return value
    def file_uploader(self, *a, **k): return None
    def data_editor(self, data, *a, **k): return data
    def container(self, *a, **k): return Container()
    def __getattr__(self, name): return _Noop()


class Container(FakeSt):
    """Coluna/expander/form: tem os mesmos widgets e funciona como context manager."""
    def __enter__(self): return self
    def __exit__(self, *a): return False


class DashboardSmoke(unittest.TestCase):
    def test_all_pages_render(self):
        import pandas  # noqa: F401  # evita evicção de extensões C (numpy) ao sair do patch.dict(sys.modules)

        fake = FakeSt()
        with mock.patch.dict(sys.modules, {"streamlit": fake}):
            names = ["dashboard.common", "dashboard.overview", "dashboard.opportunities", "dashboard.contacts",
                     "dashboard.email_review", "dashboard.reports", "dashboard.settings"]
            for n in names:
                sys.modules.pop(n, None)
            mods = {n.split(".")[1]: importlib.import_module(n) for n in names}
            s = make_settings()
            db, p, g = Database(), load_profile(TEST_PROFILE), SimulatedGmail()
            ctx = AppContext(s, db, p, g, Outreach(db, s, p, g))
            for empty in (True, False):          # primeiro sem dados, depois com dados de demonstração
                if not empty:
                    seed_demo(ctx)
                for page in ("overview", "opportunities", "contacts", "email_review", "reports", "settings"):
                    mods[page].render(ctx)
            for n in names:
                sys.modules.pop(n, None)


if __name__ == "__main__":
    unittest.main()
