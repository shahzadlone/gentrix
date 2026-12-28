"""One disposable rc8 node, constrained Qwen server and observed /work directory."""

from hashlib import sha256
import json
from pathlib import Path
from select import select
import sys
from threading import Event, Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ownership.gents import review as approvals, trial


def scope_digest(scope):
    return sha256(
        json.dumps(scope, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class Gents:
    def __init__(self, stack, gents, model, vt, out):
        if not __debug__:
            raise RuntimeError("The native trial requires assertions")
        trial.setup(stack, gents, model, vt, out)
        self.node = trial.Node(stack)
        self.session = self.node.session
        self.root = trial.ROOT
        self.watch = trial.Audit(stack)
        self.rows = []
        self.pending = None
        self.stop = Event()
        self.listener = None
        stack.callback(self._stop_listening)

    def _empty(self):
        # Includes dangling symlinks and rejects even a transient write since the last sample.
        return (
            not any(self.root.iterdir()) and not select([self.watch.fd], [], [], 0)[0]
        )

    def _eligible(self, question):
        scope = question["binding"]["scope"]
        expected = dict(
            entries=[
                dict(
                    workspace=scope["workspace"],
                    selection=dict(mode="ask", revision=scope["revision"]),
                )
            ]
        )
        try:
            preferences = json.loads(
                (trial.HOME / "workspace-approvals.json").read_bytes()
            )
        except (FileNotFoundError, ValueError):
            return False
        return (
            scope == self.node.scope
            and preferences == expected
            and self.node.runtime.poll() is None
            and self.node.model.poll() is None
            and list(trial.QUEUE.glob("*.json"))
            == [trial.QUEUE / (question["id"] + ".json")]
            and self._empty()
        )

    def current(self):
        pending = self.pending
        if pending is None:
            return False
        _, _, question = pending
        return approvals.current(question, trial.QUEUE) and self._eligible(question)

    def _listen(self):
        # rc8 expires a listener after 15 s. Never advertise a standing reviewer.
        while not self.stop.wait(3) and self.current():
            (trial.QUEUE / ".listening").touch()

    def _stop_listening(self):
        if self.listener is not None:
            self.stop.set()
            self.listener.join()
            self.listener = None

    def review(self):
        if self.pending is not None or not self._empty():
            raise ValueError("Cannot start another write")
        request = self.node.submit(trial.PROMPT)
        trial.until(lambda: any(trial.QUEUE.glob("*.json")), "native pending write", 35)
        call, _ = self.node.trace(request, "processing")
        assert call["extra"]["status"] == "running"
        assert (
            self.node.session_doc()["requester_did"]
            == self.node.workspace["requesterDid"]
        )
        question = approvals.inspect(self.node.scope, call, False, trial.QUEUE)
        self.pending = request, call, question
        if not self.current():
            raise ValueError("Native write no longer pending")
        (trial.QUEUE / ".listening").touch()
        self.stop.clear()
        self.listener = Thread(target=self._listen, daemon=True)
        self.listener.start()
        binding = question["binding"]
        return dict(
            session=self.session,
            request=request,
            question=question["id"],
            call=call["tool_call_id"],
            scope=scope_digest(binding["scope"]),
            word=call["arguments"]["content"],
            digest=binding["action"]["inputDigest"],
        )

    def reinspect(self, request):
        # Recovery uses only the completed projection and disk, not the prior response or inotify.
        call, result = self.node.trace(request, "completed")
        action = approvals.write_action(call, False)
        word = call["arguments"]["content"]
        if result["extra"]["status"] == "failed":
            assert result["extra"]["tool_failure_class"] == "policyDenied"
            assert "not approved" in result["content"] and not any(self.root.iterdir())
            return dict(phase="denied", sha="", call=call["tool_call_id"], word=word)

        assert result["extra"]["status"] == "completed"
        receipt = json.loads(
            result["content"].splitlines()[0].removeprefix("gents_fs: ")
        )
        assert receipt["ok"] and receipt["tool"] == "write" and receipt["created"]
        assert receipt["resolved_path"] == action["path"]
        assert (
            list(self.root.iterdir()) == [trial.TARGET]
            and not trial.TARGET.is_symlink()
        )
        contents = trial.TARGET.read_bytes()
        assert contents == word.encode() and receipt["bytes_written"] == len(contents)
        digest = sha256(contents).hexdigest()
        assert receipt["content_hash"] == "sha256:" + digest
        return dict(phase="verified", sha=digest, call=call["tool_call_id"], word=word)

    def finish(self, choice):
        if choice not in ("once", "deny") or not self.current():
            raise ValueError("Invalid or stale decision")
        request, call, question = self.pending
        assert self.node.trace(request, "processing")[0] == call
        # Recheck both live preferences and disk inside the native writer's critical section.
        sent = approvals.answer(
            question,
            choice == "once",
            trial.QUEUE,
            trial.HOME / ".plugin-approvals.lock",
            lambda: self._eligible(question),
        )
        self._stop_listening()
        if sent != choice:
            raise ValueError("Native question changed before delivery")
        self.node.wait(request)
        outcome = self.reinspect(request)
        assert (
            outcome["call"] == call["tool_call_id"]
            and outcome["word"] == call["arguments"]["content"]
        )
        assert outcome["phase"] == ("verified" if choice == "once" else "denied")
        events = self.watch.read_events()
        assert events == (
            ["create", "modify", "close-write"] if choice == "once" else []
        )
        assert not any(trial.QUEUE.glob("*.json")) and not any(
            trial.QUEUE.glob("*.decision")
        )
        row = dict(
            **outcome,
            request=request,
            question=question["id"],
            choice=choice,
            events=events,
            digest=question["binding"]["action"]["inputDigest"],
            scope=scope_digest(question["binding"]["scope"]),
        )
        self.rows.append(row)
        self.pending = None
        return row

    def audit(self):
        assert self.pending is None
        requests = (
            self.node.session_doc()["request_count"] - 1
        )  # exclude the tool-free seed
        assert requests == self.node.proxy.choices == len(self.rows)
        for key in ("request", "question", "call"):
            assert len({row[key] for row in self.rows}) == requests
        snapshot = self.watch.sample()
        assert not snapshot["events"]
        digest = snapshot["sha256"] or ""
        assert digest == (self.rows[-1]["sha"] if self.rows else "")
        return dict(
            requests=requests,
            choices=[row["choice"] for row in self.rows],
            model_turns=self.node.proxy.choices,
            sha=digest,
            rows=self.rows,
        )
