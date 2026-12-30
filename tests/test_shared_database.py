"""
Tests for accounts and friend invites on both kinds of database.

By default they use a temporary SQLite file. To run them on PostgreSQL too, set
TEST_DATABASE_URL to an EMPTY test database (never the real one):
    TEST_DATABASE_URL=postgresql://… .venv/bin/python -m unittest tests.test_shared_database -v
"""

import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import auth  # noqa: E402
import database  # noqa: E402
import db_connection  # noqa: E402
from marker import MarkingReport  # noqa: E402

PASSWORD = "correct horse"


class SharedDatabaseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "test.db"
        for target in (database, db_connection):
            patch = mock.patch.object(target, "DATABASE_PATH", path)
            patch.start()
            self.addCleanup(patch.stop)
        env = mock.patch.dict(os.environ, {"DATABASE_URL": os.environ.get("TEST_DATABASE_URL", "")})
        env.start()
        self.addCleanup(env.stop)
        database.init_db()
        self.tag = uuid.uuid4().hex[:8]
        self.ana, self.ben = self.sign_up("Ana"), self.sign_up("ben")

    def sign_up(self, name):
        return auth.sign_up(f"{name}_{self.tag}", name, PASSWORD, PASSWORD, "CIE", 12)

    def test_log_in_ignores_capitals_and_checks_password(self):
        self.assertEqual(auth.log_in(self.ana.username.upper(), PASSWORD), self.ana)
        with self.assertRaises(auth.AuthError):
            auth.log_in(self.ana.username, "wrong password")

    def test_username_is_unique_ignoring_capitals(self):
        with self.assertRaises(auth.AuthError):
            self.sign_up("ANA")

    def test_invite_then_accept(self):
        database.send_friend_request(self.ana.id, "@" + self.ben.username.upper())
        request, = database.incoming_requests(self.ben.id)
        self.assertEqual(request.user, self.ana)
        self.assertFalse(database.are_friends(self.ana.id, self.ben.id))
        database.respond_to_request(self.ana.id, request.request_id, True)  # the sender can't accept
        self.assertFalse(database.are_friends(self.ana.id, self.ben.id))
        database.respond_to_request(self.ben.id, request.request_id, True)
        self.assertEqual([f.user for f in database.list_friends(self.ana.id)], [self.ben])
        self.assertEqual([f.user for f in database.list_friends(self.ben.id)], [self.ana])
        database.remove_friend(self.ana.id, self.ben.id)
        self.assertEqual(database.list_friends(self.ben.id), [])

    def test_answers_vocabulary_and_quizzes(self):
        report = MarkingReport.model_construct(question_text="Q", marks_awarded=3, marks_available=4,
                                               matched_source="ms")
        with mock.patch.object(MarkingReport, "model_dump_json", return_value="{}"), \
                mock.patch.object(MarkingReport, "model_validate_json", return_value=report):
            saved = database.save_attempt(self.ana.id, "CIE", 12, "Is 50% a lot?", "Yes", report, {"year": 2026})
            self.assertEqual(database.get_attempt(self.ana.id, saved).question, "Is 50% a lot?")
            self.assertIsNone(database.get_attempt(self.ben.id, saved))
        for knew_it in (True, True, False):
            database.record_vocab(self.ana.id, "CIE", "profit", knew_it)
        self.assertEqual(database.vocab_progress(self.ana.id, "CIE"), {"profit": {"box": 1, "correct": 2, "wrong": 1}})
        database.save_quiz(self.ana.id, "CIE", 12, 7, 10)
        self.assertEqual(database.list_quizzes(self.ana.id, "CIE")[0]["score"], 7)
        stats = database.friend_stats(self.ana.id)
        self.assertEqual((stats.answers_marked, stats.recent_average, stats.streak.current), (1, 0.75, 1))


if __name__ == "__main__":
    unittest.main()
