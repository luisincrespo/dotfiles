#!/usr/bin/env python3
"""Tests for reading Codex's logs. Run: `python3 <this file>`.

Most records are ones Codex 0.136 to 0.180 wrote, cut down to what the reader looks at; the rest
are made up in the same form.
"""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import codex_logs  # noqa: E402
from codex_logs import Log  # noqa: E402
from transcripts import Subagent  # noqa: E402

AT = "2026-12-24T12:00:00.000Z"
PARENT = "01a2bfe7-22b7-7751-8fc6-55433fe3e7d1"
PARENTS_TURN = "01a2bfe7-22de-7ee2-96c7-f04e42fc7826"
OWN = "01a2bfe7-2389-70e2-87a1-600893962b95"
"""An id made after the parent's turn began and before the log's own did."""
OWN_TURN = "01a2bfe7-23ad-7c83-963f-f26e10a3cb03"
NEXT_TURN = "01a2bfe7-2400-7c83-963f-f26e10a3cb03"


def record(kind: str, **payload: object) -> dict:
    """@returns a log's record."""
    return {"timestamp": AT, "type": kind, "payload": payload}


def header(id: str = OWN, **more: object) -> dict:
    """@returns a log's first record."""
    return record("session_meta", **{"id": id, "cli_version": "0.180.0", "source": "cli", **more})


def turn(model: str = "model-a", id: str = OWN_TURN) -> dict:
    """@returns the record that says what model a turn is on."""
    return record("turn_context", turn_id=id, model=model)


def asked(text: str) -> dict:
    """@returns a user's message."""
    return record("response_item", type="message", role="user",
                  content=[{"type": "input_text", "text": text}])


def called() -> dict:
    """@returns a model's call of a tool."""
    return record("response_item", type="function_call", name="exec_command", arguments="{}")


def used(tokens: int) -> dict:
    """@returns what a response that read that many tokens and wrote a tenth used, as logged."""
    return {"input_tokens": tokens, "cached_input_tokens": 0, "output_tokens": tokens // 10,
            "reasoning_output_tokens": 1, "total_tokens": tokens + tokens // 10}


def replied() -> dict:
    """@returns what the command a model called gave back."""
    return record("response_item", type="function_call_output", output="hi")


def said() -> dict:
    """@returns a model's message."""
    return record("response_item", type="message", role="assistant", content=[])


def done() -> dict:
    """@returns the event that ends a turn."""
    return record("event_msg", type="task_complete")


def ran_at(tier: Optional[str], **more: object) -> dict:
    """@returns the event that says what service tier a session is on."""
    return record("event_msg", type="thread_settings_applied",
                  thread_settings={"service_tier": tier}, **more)


def recorded(id: str, tokens: int, **more: object) -> dict:
    """@returns the record of a response's tokens that newer versions write."""
    return record("token_usage_record", **{"response_id": id, "turn_id": OWN_TURN,
                                           "model": "model-a", "usage": used(tokens), **more})


def counted(tokens: int, total: int) -> dict:
    """@returns the event every version writes after a response."""
    return record("event_msg", type="token_count", info={
        "last_token_usage": used(tokens), "total_token_usage": used(total)})


class CodexLogsTest(unittest.TestCase):
    """Tests that write logs to disk."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def read(self, *records: dict) -> Log:
        """@returns what's read from a log holding these."""
        path = self.home / "rollout-1.jsonl"
        path.write_text("".join(f"{json.dumps(each, separators=(',', ':'))}\n" for each in records))
        return codex_logs.read_log(path)

    @staticmethod
    def read_and_model(log: Log) -> list[tuple]:
        """@returns the context each response read, and its model."""
        return [(usage.context_tokens, usage.model) for usage in log.responses]


class ResponsesTest(CodexLogsTest):
    def test_each_form_gives_each_response_once(self) -> None:
        # Arrange
        nameless = {"model": None}
        forms = {
            "named": [recorded("1", 1000), counted(1000, 1000), recorded("2", 2000),
                      counted(2000, 3000)],
            "without the model": [recorded("1", 1000, **nameless), counted(1000, 1000),
                                  recorded("2", 2000, **nameless), counted(2000, 3000)],
            "events only": [counted(1000, 1000), counted(1000, 1000), counted(2000, 3000)],
            "the turn's record again": [recorded("1", 1000), turn(), counted(1000, 1000),
                                        recorded("2", 2000), counted(2000, 3000)],
        }
        for form, records in forms.items():
            with self.subTest(form):

                # Act
                log = self.read(header(), turn(), asked("Hi"), called(), *records)

                # Assert
                self.assertEqual(self.read_and_model(log), [(1000, "model-a"), (2000, "model-a")])
                self.assertEqual((log.subagent, log.session, log.unread), (None, OWN, ""))

    def test_tokens_are_split_as_they_are_priced(self) -> None:
        # Arrange
        usage = {"input_tokens": 1000, "cached_input_tokens": 700, "cache_write_input_tokens": 200,
                 "output_tokens": 50, "reasoning_output_tokens": 40, "total_tokens": 1050}

        # Act
        log = self.read(header(), turn(), recorded("1", 0, usage=usage))

        # Assert
        response = log.responses[0]
        self.assertEqual((response.input_tokens, response.cache_read_tokens,
                          response.cache_write_5m_tokens, response.output_tokens),
                         (100, 700, 200, 50))
        self.assertEqual((response.response_id, response.at),
                         ("1", datetime(2026, 12, 24, 12, tzinfo=timezone.utc)))

    def test_a_session_kept_across_an_update_counts_both_forms(self) -> None:
        # Act
        log = self.read(header(), turn(), counted(1000, 1000), turn("model-b", NEXT_TURN),
                        recorded("1", 2000, turn_id=NEXT_TURN, model=None), counted(2000, 3000))

        # Assert
        self.assertEqual(self.read_and_model(log), [(1000, "model-a"), (2000, "model-b")])

    def test_a_turn_that_names_no_model_is_on_the_last_ones(self) -> None:
        # Arrange
        compacting = record("event_msg", type="task_started", turn_id=NEXT_TURN)

        # Act
        log = self.read(header(), turn(), compacting, counted(1000, 1000))

        # Assert
        self.assertEqual(self.read_and_model(log), [(1000, "model-a")])

    def test_a_turn_is_only_a_copy_in_a_fork_and_by_an_id_that_tells(self) -> None:
        # Act
        logs = [self.read(header(), turn(id=PARENTS_TURN), counted(1000, 1000)),
                self.read(header(forked_from_id=PARENT), turn(id="0"), counted(1000, 1000))]

        # Assert
        self.assertEqual([len(log.responses) for log in logs], [1, 1])

    def test_a_speed_with_prices_of_its_own_is_part_of_the_models_name(self) -> None:
        # Arrange
        names = {}
        for tier in (None, "default", "priority", "flex"):

            # Act
            log = self.read(header(), turn(), ran_at(tier), recorded("1", 1000))
            names[tier] = log.responses[0].model

        # Assert
        self.assertEqual(names, {None: "model-a", "default": "model-a",
                                 "priority": "model-a (fast)", "flex": "model-a (flex)"})

    def test_a_fork_runs_at_its_own_speed_not_its_parents(self) -> None:
        # Arrange
        parents, own = ran_at("priority", thread_id=PARENT), ran_at("priority", thread_id=OWN)

        # Act
        models = [self.read(header(forked_from_id=PARENT), header(PARENT), turn(id=PARENTS_TURN),
                            settings, turn(), recorded("1", 1000)).responses[0].model
                  for settings in (parents, own)]

        # Assert
        self.assertEqual(models, ["model-a", "model-a (fast)"])

    def test_a_count_repeated_after_an_event_without_one_isnt_new(self) -> None:
        # Arrange
        limits = record("event_msg", type="token_count", info=None)

        # Act
        log = self.read(header(), turn(), counted(1000, 1000), limits, counted(1000, 1000))

        # Assert
        self.assertEqual((self.read_and_model(log), log.unread), ([(1000, "model-a")], ""))

    def test_a_response_that_names_its_model_doesnt_need_its_turn_to(self) -> None:
        # Arrange
        unnamed = record("turn_context", turn_id=OWN_TURN)

        # Act
        named, nameless = (self.read(header(), unnamed, recorded("1", 1000, model=model))
                           for model in ("model-a", None))

        # Assert
        self.assertEqual((self.read_and_model(named), named.unread), ([(1000, "model-a")], ""))
        self.assertEqual((nameless.responses, nameless.unread), ([], "begun on version 0.180.0"))

    def test_a_forks_copy_of_its_parent_is_left_to_the_parent(self) -> None:
        # Arrange
        copied = [header(PARENT, cli_version="0.1"), turn("model-b", PARENTS_TURN),
                  asked("Read and apply passes/fd-self-review/passes/ux.md."), called(),
                  counted(1000, 1000), recorded("1", 1000, turn_id=PARENTS_TURN)]
        spawned = {"subagent": {"thread_spawn": {"parent_thread_id": PARENT}}}

        # Act
        log = self.read(header(forked_from_id=PARENT, source=spawned), *copied, turn(),
                        asked("Look around."), counted(3000, 4000))
        only_copied = self.read(header(forked_from_id=PARENT, source=spawned), *copied)

        # Assert
        self.assertEqual(self.read_and_model(log), [(3000, "model-a")])
        self.assertEqual((log.session, log.subagent.passes, log.unread), (PARENT, (), ""))
        self.assertEqual((only_copied.responses, only_copied.unread), ([], ""))


class SubagentTest(CodexLogsTest):
    def subagent(self, source: object, *records: dict, **more: object) -> Subagent:
        """@returns the subagent of a log with that source."""
        return self.read(header(source={"subagent": source}, **more), turn(), *records).subagent

    def test_a_pass_is_known_by_the_subagents_name_or_what_it_was_asked(self) -> None:
        # Arrange
        named = {"agent_path": "/root/pass_customer_data", "agent_nickname": "Ada"}
        again = {"agent_path": "/root/review/pass_ux_2"}
        other = {"agent_path": "/root/bypass_ux"}
        brief = asked("Read and apply `/h/fd-self-review/passes/cost.md`.")

        # Act
        subagents = [self.subagent({"thread_spawn": spawned}, *records) for spawned, *records in (
            (named,), (again,), (other,), ({"agent_nickname": "Ada"}, brief),
            ({"agent_role": "explorer"}, asked("Look."), recorded("1", 1), brief))]

        # Assert
        self.assertEqual(subagents, [
            Subagent("subagent", "pass_customer_data", ("customer-data",)),
            Subagent("subagent", "pass_ux_2", ("ux",)),
            Subagent("subagent", "bypass_ux", ()),
            Subagent("subagent", "Ada", ("cost",)),
            Subagent("explorer", "", ())])

    def test_one_codex_started_itself_is_named_by_what_it_does(self) -> None:
        # Act
        kinds = [self.subagent(source).kind for source in ("review", {"other": "guardian"})]

        # Assert
        self.assertEqual(kinds, ["review", "guardian"])

    def test_it_belongs_to_the_session_that_started_it(self) -> None:
        # Arrange
        by_older = {"thread_spawn": {"parent_thread_id": PARENT}}

        # Act
        sessions = [self.read(header(source={"subagent": source}, **more), turn()).session
                    for source, more in ((by_older, {}), ("review", {"parent_thread_id": PARENT}),
                                         ("review", {"forked_from_id": PARENT}),
                                         (by_older, {"session_id": "root"}))]

        # Assert
        self.assertEqual(sessions, [PARENT, PARENT, PARENT, "root"])


class UnreadTest(CodexLogsTest):
    def test_a_turn_whose_answer_has_no_tokens_leaves_the_log_unread(self) -> None:
        # Arrange
        unknown = record("tokens", n=1)
        logs = {
            "a call": [turn(), called(), unknown, done()],
            "a message": [turn(), said(), done()],
            "an answer before one that was cut off": [
                turn(), called(), replied(), called(), record("event_msg", type="turn_aborted")],
            "an answer before one still coming": [turn(), called(), replied(), said()],
            "a turn after one that was read": [
                turn(), said(), recorded("1", 1000), done(), turn(id=NEXT_TURN), said(), done()],
            "a turn before one that was read": [
                turn(), said(), unknown, turn(id=NEXT_TURN), recorded("1", 1000), done()],
        }
        for why, records in logs.items():
            with self.subTest(why):

                # Act
                log = self.read(header(), *records)

                # Assert
                self.assertEqual(log.unread, "begun on version 0.180.0")

    def test_a_log_with_no_header_is_unread_too(self) -> None:
        # Act
        unread = [self.read(*records).unread for records in ([record("started")], [])]

        # Assert
        self.assertEqual(unread, ["begun on an unknown version", ""])

    def test_a_log_with_nothing_more_to_count_isnt_unread(self) -> None:
        # Arrange
        cut_off = record("event_msg", type="turn_aborted")
        logs = {"not answered yet": [turn(), asked("Hi")],
                "still running the commands it called": [turn(), said(), called(), called()],
                "answering again": [turn(), called(), replied(), counted(1000, 1000), called()],
                "stopped before the tokens came": [turn(), said(), cut_off, turn(id=NEXT_TURN)],
                "holds the answer of the review it started": [asked("Review"), said(), done()]}
        for why, records in logs.items():
            with self.subTest(why):

                # Act
                log = self.read(header(), *records)

                # Assert
                self.assertEqual(log.unread, "")

    def test_a_turn_that_was_never_ended_is_over_once_its_log_is_left_alone(self) -> None:
        # Arrange
        records = [header(), turn(), said()]
        path = self.home / "rollout-1.jsonl"
        unread = {}
        for minutes in (50, 70):
            self.read(*records)
            os.utime(path, (time.time() - minutes * 60,) * 2)

            # Act
            unread[minutes] = codex_logs.read_log(path).unread

        # Assert
        self.assertEqual(unread, {50: "", 70: "begun on version 0.180.0"})

    def test_a_record_in_a_form_not_known_costs_only_what_it_held(self) -> None:
        # Arrange
        nameless = recorded("1", 5000, model=None)
        odd = {
            "not a record": ["token_count"],
            "no payload to read": {"type": "event_msg", "payload": "token_count"},
            "a model that isn't a name": recorded("1", 5000, model={"slug": "model-a"}),
            "a time that isn't text": {**recorded("1", 5000), "timestamp": 1798113600000},
            "no tokens where they were": record("token_usage_record", response_id="1"),
            "tokens that aren't numbers": recorded("1", 0, usage={"output_tokens": {"text": 1}}),
            "a count that isn't one": record("event_msg", type="token_count", info="5000"),
            "settings that aren't": record("event_msg", type="thread_settings_applied",
                                           thread_settings="priority"),
        }
        for why, held in odd.items():
            with self.subTest(why):

                # Act
                log = self.read(header(), turn(), held, recorded("2", 1000))

                # Assert
                self.assertEqual((self.read_and_model(log), log.unread),
                                 ([(1000, "model-a")], "begun on version 0.180.0"))
        self.assertEqual(self.read(header(), nameless).unread, "begun on version 0.180.0")

    def test_a_header_in_a_form_not_known_doesnt_lose_the_responses(self) -> None:
        # Arrange
        odd = [record("session_meta"), {"type": "session_meta", "payload": "session_meta"},
               header(source={"subagent": {"thread_spawn": "by a session"}})]

        # Act
        logs = [self.read(first, turn(), recorded("1", 1000)) for first in odd]

        # Assert
        self.assertEqual([self.read_and_model(log) for log in logs], [[(1000, "model-a")]] * 3)
        self.assertEqual([log.unread for log in logs], [
            "begun on an unknown version", "begun on an unknown version",
            "begun on version 0.180.0"])

    def test_what_the_report_compares_and_looks_up_is_always_of_one_kind(self) -> None:
        # Arrange
        odd = {**recorded("1", 1000, response_id=["1"]), "timestamp": "2026-12-24T12:00:00"}

        # Act
        response = self.read(header(), turn(), odd).responses[0]

        # Assert
        self.assertEqual((response.response_id, response.at.tzinfo), ("['1']", timezone.utc))


class LogsWrittenSinceTest(CodexLogsTest):
    def test_archived_and_compressed_logs_are_found_and_old_ones_arent(self) -> None:
        # Arrange
        since = datetime(2026, 12, 24, tzinfo=timezone.utc)
        for name, age in (("sessions/2026/12/24/rollout-1.jsonl", 0), ("sessions/index.json", 0),
                          ("sessions/2026/12/24/rollout-1.jsonl.lock", 0),
                          ("archived_sessions/rollout-2.jsonl", 1),
                          ("archived_sessions/rollout-3.jsonl.zst", 1),
                          ("sessions/rollout-4.jsonl", -1), ("rollout-5.jsonl", 1)):
            path = self.home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")
            os.utime(path, (since.timestamp() + age,) * 2)

        # Act
        with mock.patch.object(codex_logs, "CODEX_DIR", self.home):
            found = sorted(codex_logs.logs_written_since(since), key=lambda path: path.name)

        # Assert
        self.assertEqual([path.name for path in found],
                         ["rollout-1.jsonl", "rollout-2.jsonl", "rollout-3.jsonl.zst"])
        self.assertEqual(codex_logs.read_log(found[2]).unread, "compressed")

    def test_a_log_codex_moves_meanwhile_is_unread(self) -> None:
        # Arrange
        moved = self.home / "sessions" / "rollout-1.jsonl"
        moved.parent.mkdir()
        moved.symlink_to(self.home / "gone")  # listed, but can't be looked at or opened

        # Act
        with mock.patch.object(codex_logs, "CODEX_DIR", self.home):
            found = list(codex_logs.logs_written_since(datetime(2026, 12, 24, tzinfo=timezone.utc)))

        # Assert
        self.assertEqual([codex_logs.read_log(path).unread for path in found],
                         ["that couldn't be opened"])


if __name__ == "__main__":
    unittest.main()
