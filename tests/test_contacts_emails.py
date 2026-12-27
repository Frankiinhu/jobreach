import json
import unittest

from database.db import Database
from modules.company_research import PoliteFetcher, RobotsDisallowed, discover_careers_links
from modules.email_generator import generate_email
from modules.guardrails import count_words, validate_email
from modules.profile import load_profile
from modules.recruiter_finder import (
    add_contact,
    add_contact_without_email,
    contacts_from_job_posting,
    contacts_from_official_page,
    forget_contact,
    mark_do_not_contact,
    sendable,
    validate_contact,
)
from tests.helpers import TEST_PROFILE


class ContactProvenance(unittest.TestCase):
    def test_rejects_without_source_or_with_guessed_type(self):
        self.assertFalse(validate_contact("joao.silva@acme.com", "job_posting", "", "joao.silva@acme.com").ok)
        v = validate_contact("joao.silva@acme.com", "inferred_pattern", "https://acme.com", "joao.silva@acme.com")
        self.assertFalse(v.ok)
        self.assertEqual(v.email_status, "nao_verificado")

    def test_email_must_appear_literally_in_source(self):
        self.assertFalse(validate_contact("rh@acme.com", "job_posting", "https://acme.com/v", "Envie para vagas@acme.com").ok)
        v = validate_contact("rh@acme.com", "job_posting", "https://acme.com/v", "Envie para RH@acme.com hoje")
        self.assertTrue(v.ok)
        self.assertEqual(v.email_status, "verificado_publicado")

    def test_attested_needs_url_and_flag(self):
        self.assertFalse(validate_contact("a@b.com", "manual_user_attested", "https://b.com", None, attested=False).ok)
        self.assertFalse(validate_contact("a@b.com", "manual_user_attested", "", None, attested=True).ok)
        self.assertEqual(validate_contact("a@b.com", "manual_user_attested", "https://b.com", None, attested=True).email_status, "atestado_usuario")

    def test_warnings_noreply_freemail_domain(self):
        self.assertFalse(validate_contact("noreply@acme.com", "job_posting", "https://a", "noreply@acme.com").ok)
        v = validate_contact("rh.acme@gmail.com", "job_posting", "https://a", "rh.acme@gmail.com")
        self.assertTrue(v.ok and any("gratuito" in w for w in v.warnings))
        v = validate_contact("rh@outra.com", "job_posting", "https://a", "rh@outra.com", company_domain="acme.com")
        self.assertTrue(any("difere" in w for w in v.warnings))

    def test_rejected_contact_is_not_stored(self):
        db = Database()
        cid, v = add_contact(db, "Acme", email="x@acme.com", source_type="job_posting", source_url="")
        self.assertIsNone(cid)
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM contacts"), 0)

    def test_from_job_posting_and_no_email_contact(self):
        db, p = Database(), load_profile(TEST_PROFILE)
        from modules.job_search import ingest
        rep = ingest(db, p, [{"title": "Estágio em Dados", "company": "Acme", "url": "https://acme.com/v/1",
                              "description": "Python. Envie o currículo para talentos@acme.com.br"}], "t")
        ids = contacts_from_job_posting(db, rep.new_ids[0])
        self.assertEqual(len(ids), 1)
        c = db.get("contacts", ids[0])
        assert c is not None
        self.assertEqual((c["email"], c["source_type"], c["email_status"]), ("talentos@acme.com.br", "job_posting", "verificado_publicado"))
        self.assertIn("talentos@acme.com.br", c["evidence_snippet"])
        opp_row = db.get("opportunities", rep.new_ids[0])
        assert opp_row is not None
        self.assertEqual(opp_row["crm_status"], "Contato identificado")
        cid = add_contact_without_email(db, "Acme", "https://acme.com/carreiras")
        no_email_contact = db.get("contacts", cid)
        assert no_email_contact is not None
        self.assertFalse(sendable(no_email_contact)[0])

    def test_dnc_and_forget_keep_suppression(self):
        db = Database()
        cid, _ = add_contact(db, "Acme", email="a@b.com", source_type="manual_user_attested", source_url="https://b.com", attested=True)
        assert cid is not None
        mark_do_not_contact(db, cid, "pediu")
        dnc_contact = db.get("contacts", cid)
        assert dnc_contact is not None
        self.assertFalse(sendable(dnc_contact)[0])
        forget_contact(db, cid)
        self.assertIsNone(db.get("contacts", cid))
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM suppression WHERE email='a@b.com'"), 1)
        again, v = add_contact(db, "Acme", email="a@b.com", source_type="manual_user_attested", source_url="https://b.com", attested=True)
        self.assertIsNone(again)


class PoliteFetching(unittest.TestCase):
    PAGES = {
        "https://acme.com/robots.txt": "User-agent: *\nDisallow: /privado/",
        "https://acme.com/carreiras": '<html><a href="mailto:rh@acme.com">RH</a> <a href="/trabalhe-conosco">Trabalhe conosco</a> contato: recrutamento@acme.com</html>',
        "https://acme.com/privado/x": "segredo@acme.com",
    }

    def fetcher(self, pages=None):
        pages = self.PAGES if pages is None else pages
        sleeps: list[float] = []
        f = PoliteFetcher("bot", lambda u: pages.get(u), delay=1.0, sleep=sleeps.append)
        return f, sleeps

    def test_respects_robots_and_delay(self):
        f, sleeps = self.fetcher()
        with self.assertRaises(RobotsDisallowed):
            f.get("https://acme.com/privado/x")
        f.get("https://acme.com/carreiras")
        f.get("https://acme.com/carreiras")
        self.assertEqual(sleeps, [1.0])

    def test_unreachable_robots_is_denied(self):
        def boom(url):
            raise ConnectionError()
        self.assertFalse(PoliteFetcher("bot", boom).allowed("https://x.com/a"))

    def test_extract_contacts_and_links(self):
        db = Database()
        f, _ = self.fetcher()
        ids = contacts_from_official_page(db, f, "Acme", "https://acme.com/carreiras")
        emails = set()
        for i in ids:
            row = db.get("contacts", i)
            assert row is not None
            emails.add(row["email"])
        self.assertEqual(emails, {"rh@acme.com", "recrutamento@acme.com"})
        self.assertEqual(discover_careers_links(f, "https://acme.com/carreiras"), ["https://acme.com/trabalhe-conosco"])


PROFILE = load_profile(TEST_PROFILE)
CONTACT = {"name": "Mariana Souza", "company": "Acme"}


def opp(area="A", lang="pt", title="Estágio em Dados", matched=None):
    return {"id": 3, "title": title, "company": "Acme", "area": area, "language": lang,
            "matched_json": json.dumps(matched or [{"skill": "sql", "level": "pratica_projeto"}, {"skill": "apis rest", "level": "pratica_projeto"}, {"skill": "aws", "level": "academico"}])}


class EmailGeneration(unittest.TestCase):
    def test_all_areas_and_languages_in_range_and_clean(self):
        for area in "ABCD":
            for lang in ("pt", "en"):
                d = generate_email(PROFILE, CONTACT, opp(area, lang), "vaga", lang)
                self.assertEqual(d.errors, [], (area, lang))
                self.assertTrue(80 <= d.words <= 150, (area, lang, d.words))
                self.assertEqual(d.language, lang)

    def test_personalization_changes_text(self):
        a = generate_email(PROFILE, CONTACT, opp("A"), "vaga", "pt").body
        d = generate_email(PROFILE, CONTACT, opp("D"), "vaga", "pt").body
        self.assertNotEqual(a, d)
        self.assertIn("Scikit-Learn", d)
        self.assertIn("Pandas", a)

    def test_no_attachment_claim_unless_attached(self):
        no = generate_email(PROFILE, CONTACT, opp(), "vaga", "pt", with_attachment=False)
        yes = generate_email(PROFILE, CONTACT, opp(), "vaga", "pt", with_attachment=True)
        self.assertNotIn("anexo", no.body.lower())
        self.assertIn("anexo", yes.body.lower())
        self.assertEqual(yes.errors, [])

    def test_automation_described_faithfully(self):
        body = generate_email(PROFILE, CONTACT, opp("A"), "vaga", "pt").body.lower()
        self.assertIn("apoiar a conferência", body)
        self.assertNotIn("aprova", body)

    def test_other_kinds(self):
        for kind in ("espontanea", "encaminhamento", "followup"):
            for lang in ("pt", "en"):
                d = generate_email(PROFILE, {"name": "", "company": "Acme"}, opp(lang=lang), kind, lang, parent_subject="Interesse - X")
                self.assertEqual(d.errors, [], (kind, lang))
                if kind == "followup":
                    self.assertTrue(d.subject.startswith("Re:"))
                    self.assertLess(d.words, 70)
        self.assertTrue(generate_email(PROFILE, CONTACT, opp(), "espontanea", "pt").subject.startswith("Apresentação"))

    def test_signature_omits_blank_fields_and_phone(self):
        body = generate_email(PROFILE, CONTACT, opp(), "vaga", "pt").body
        self.assertNotIn("(81)", body)
        self.assertNotIn("None", body)
        self.assertNotIn("[", body)

    def test_requires_identity(self):
        from modules.profile import Profile
        with self.assertRaises(ValueError):
            generate_email(Profile({"identity": {}, "skills": []}), CONTACT, opp(), "vaga")


class Guardrails(unittest.TestCase):
    def check(self, text, **kw):
        return validate_email("Assunto", text + "\n\nAtenciosamente,\nFrancisco", PROFILE, kind=kw.pop("kind", "followup"), **kw)

    def test_blocks_unsupported_skills(self):
        r = self.check("Tenho experiência com Docker, Kubernetes e Redis.")
        self.assertFalse(r.ok)
        self.assertTrue(any("Redis" in e for e in r.errors))

    def test_ignores_terms_from_job_title(self):
        r = validate_email("Interesse na vaga de Estágio em Java", "Olá.\n\nAtenciosamente,\nF", PROFILE, kind="followup", ignore_terms=["Estágio em Java"])
        self.assertTrue(r.ok, r.errors)

    def test_blocks_fabrications(self):
        for bad in ["Tenho 3 anos de experiência.", "Reduzi o tempo em 40%.", "Sou especialista em dados.",
                    "Minha automação aprovava os pagamentos.", "Olá [NOME]", "Currículo em anexo."]:
            self.assertFalse(self.check(bad).ok, bad)

    def test_allows_honest_text(self):
        self.assertTrue(self.check("Uso Python, Pandas, SQL e APIs REST em projetos.").ok)

    def test_word_count_excludes_signature(self):
        self.assertEqual(count_words("um dois três\n\nAtenciosamente,\nFulano de Tal"), 3)


class FakeAI:
    def __init__(self, text=None, exc=None):
        self.text, self.exc = text, exc

    def refine_email(self, draft, facts, job, with_attachment=False):
        if self.exc:
            raise self.exc
        return self.text


class AIRefinement(unittest.TestCase):
    def base(self):
        return generate_email(PROFILE, CONTACT, opp(), "vaga", "pt")

    def test_clean_ai_text_accepted(self):
        self.base()
        text = ("Olá, Mariana.\n\nSou estudante de Sistemas de Informação na UFRPE e vi a vaga de Estágio em Dados na Acme, "
                "que parece combinar bem com o que venho estudando. Em uma experiência anterior como auxiliar administrativo, desenvolvi em Python "
                "uma automação que lia extratos bancários em PDF e usava Pandas para cruzar os nomes com o cadastro de alunos, "
                "apoiando a conferência mensal de pagamentos. Também uso SQL e APIs REST em projetos acadêmicos e pessoais. "
                "Tenho certificação Cambridge C1 Advanced em inglês. Gostaria de saber se podemos conversar sobre a posição "
                "e o processo seletivo. Agradeço a atenção!\n\nAtenciosamente,\nFrancisco Magalhães")
        d = generate_email(PROFILE, CONTACT, opp(), "vaga", "pt", ai=FakeAI(("Assunto IA", text)))
        self.assertTrue(d.ai_used)
        self.assertEqual(d.subject, "Assunto IA")

    def test_ai_inventing_skills_is_rejected(self):
        bad = ("Olá.\n\nTenho forte experiência com Kubernetes, Docker e Java, e 5 anos de experiência. "
               + "palavra " * 70 + "\n\nAtenciosamente,\nF")
        d = generate_email(PROFILE, CONTACT, opp(), "vaga", "pt", ai=FakeAI(("X", bad)))
        self.assertFalse(d.ai_used)
        self.assertEqual(d.body, self.base().body)
        self.assertTrue(any("reprovado" in w for w in d.warnings))

    def test_ai_failure_falls_back(self):
        d = generate_email(PROFILE, CONTACT, opp(), "vaga", "pt", ai=FakeAI(exc=TimeoutError()))
        self.assertFalse(d.ai_used)
        self.assertEqual(d.errors, [])
        self.assertTrue(any("IA indisponível" in w for w in d.warnings))


if __name__ == "__main__":
    unittest.main()
