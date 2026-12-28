from datetime import datetime
from pathlib import Path

from config import load_settings
from database.db import Database
from modules.gmail_client import SimulatedGmail
from modules.outreach import Outreach
from modules.profile import load_profile
from modules.recruiter_finder import add_contact

TEST_PROFILE = Path(__file__).parent.parent / "profile.example.yaml"


def make_settings(**env):
    base = {"GMAIL_MODE": "simulation", "DB_PATH": ":memory:", "PROFILE_PATH": str(TEST_PROFILE)}
    base.update(env)
    return load_settings(env=base, use_dotenv=False)


class Clock:
    def __init__(self, dt):
        self.dt = dt

    def __call__(self):
        return self.dt


def make_env(mode="simulation", now=datetime(2026, 11, 23, 10, 0), **env):
    settings = make_settings(GMAIL_MODE=mode, **env)
    db = Database(":memory:")
    profile = load_profile(TEST_PROFILE)
    gmail = SimulatedGmail()
    clock = Clock(now)
    out = Outreach(db, settings, profile, gmail, clock=clock)
    return settings, db, profile, gmail, out, clock


def seed_contact(db, n=1, **kw):
    cid, v = add_contact(db, kw.pop("company", "Empresa Teste"), name=kw.pop("name", "Ana Teste"),
                         email=f"rh{n}@example.com", source_type="manual_user_attested",
                         source_url="https://example.com/fonte", attested=True, **kw)
    assert cid, v.errors
    return cid


def seed_opp(db, profile, title="Estágio em Análise de Dados", company="Empresa Teste", url="https://example.com/v/1"):
    from modules.job_search import ingest
    rep = ingest(db, profile, [{"title": title, "company": company, "location": "Recife, PE",
                                "url": url, "description": "Cursando SI. Python, Pandas e SQL. Mentoria."}], "test")
    return rep.new_ids[0]
