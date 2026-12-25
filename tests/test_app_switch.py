"""Switch collection in the controller: the carry, lifecycle tickets and what a create reports."""

import json
import threading

import pytest

from controller_helpers import TIMEOUT, make_controller, wait_until
from opticfilm_linux.app.state import Created, SwitchCarry
from opticfilm_linux.batch.model import BatchDefaults, SlotOrientation
from opticfilm_linux.batch.store import MANIFEST_FILE, BatchStore
from opticfilm_linux.scanner.base import ScannerStatus


@pytest.fixture
def c(sweep600_dir):
    controller = make_controller(sweep600_dir)
    yield controller
    controller.shutdown()


def _stored(directory, defaults=None, **layout):
    BatchStore.create(directory, directory.name, defaults=defaults, **layout).close()
    return directory


def _drain(controller):
    controller._command.submit(lambda: None).result(timeout=TIMEOUT)


def _open(controller, directory, readonly=False):
    ticket = controller.open_batch(directory, readonly=readonly)
    wait_until(controller, lambda: controller.state().lifecycle_finished >= ticket)
    return ticket


def _switch(controller):
    ticket = controller.switch_close(controller.state().batch_session)
    wait_until(controller, lambda: controller.state().lifecycle_finished >= ticket)
    return ticket


def test_switch_close_publishes_the_carry_with_edits_queued_before_it(c, tmp_path):
    a = _stored(tmp_path / "A", BatchDefaults(dpi=600), collection="Fam", section_size=90)
    _open(c, a)
    wait_until(c, lambda: c.state().can_scan)  # scan_ready reads the scanner's answer
    c.set_batch_orientation(90, True)  # queued just before the switch
    _switch(c)
    state = c.state()
    carry = state.switch_carry
    assert state.batch_dir is None and state.batch_session == 0
    assert carry == SwitchCarry(
        a, False, True, BatchDefaults(dpi=600, rotation=90, mirror=True), 90
    )


def test_a_stale_session_number_closes_nothing(c, tmp_path):
    a = _stored(tmp_path / "A")
    _open(c, a)
    session = c.state().batch_session
    ticket = c.switch_close(session + 5)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    state = c.state()
    assert state.batch_dir == a and state.switch_carry is None
    assert state.banner.message == "The batch changed. Press Switch collection again."


def test_a_refused_close_gives_ticket_zero_and_no_carry(c, tmp_path):
    _open(c, _stored(tmp_path / "A"))
    c._set(_holder_busy=True)  # an eject or load is reserved
    assert c.switch_close(c.state().batch_session) == 0
    wait_until(c, lambda: c.state().banner is not None)
    assert c.state().batch_dir is not None and c.state().switch_carry is None
    assert c.state().lifecycle_finished == 1  # only the open ran


@pytest.mark.parametrize("action", ["close", "open", "create"])
def test_the_carry_describes_only_the_batch_just_closed(c, tmp_path, action):
    a = _stored(tmp_path / "A")
    b = _stored(tmp_path / "B")
    _open(c, a)
    _switch(c)
    assert c.state().switch_carry is not None
    if action == "close":
        ticket = c.close_batch()
    elif action == "open":
        ticket = c.open_batch(b)
    else:
        ticket = c.new_batch(tmp_path / "N", "N", "", None, 600)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    assert c.state().switch_carry is None


def test_a_read_only_batch_gives_a_read_only_carry_that_is_not_scan_ready(c, tmp_path):
    a = _stored(tmp_path / "A")
    _open(c, a, readonly=True)
    _switch(c)
    carry = c.state().switch_carry
    assert carry.readonly is True and carry.scan_ready is False


def test_scan_ready_follows_the_scanner_as_the_batch_closed(sweep600_dir, tmp_path):
    c = make_controller(sweep600_dir, statuses=(ScannerStatus.NOT_READY,))
    try:
        _open(c, _stored(tmp_path / "A"))
        wait_until(c, lambda: c.state().scanner is ScannerStatus.NOT_READY)
        _switch(c)
        assert c.state().switch_carry.scan_ready is False
    finally:
        c.shutdown()


@pytest.mark.parametrize("busy", ["queued", "running"])
def test_a_scan_queued_or_running_as_the_batch_closes_is_not_scan_ready(c, tmp_path, busy):
    _open(c, _stored(tmp_path / "A"))
    wait_until(c, lambda: c.state().can_scan)
    if busy == "queued":
        with c._lock:
            c._scans_queued += 1  # submitted, not yet handed to the runner
    else:
        c._session.runner.scan_pending = lambda: True
    try:
        _switch(c)
    finally:
        if busy == "queued":
            with c._lock:
                c._scans_queued -= 1
    assert c.state().switch_carry.scan_ready is False


def test_a_double_click_on_switch_collection_shows_no_banner(c, tmp_path):
    _open(c, _stored(tmp_path / "A"))
    session = c.state().batch_session
    first, second = c.switch_close(session), c.switch_close(session)
    wait_until(c, lambda: c.state().lifecycle_finished >= max(first, second))
    assert c.state().switch_carry is not None and c.state().banner is None


def test_scan_ready_when_the_scanner_was_ready(c, tmp_path):
    _open(c, _stored(tmp_path / "A"))
    wait_until(c, lambda: c.state().can_scan)
    _switch(c)
    assert c.state().switch_carry.scan_ready is True


def test_the_carry_is_published_with_the_session_already_gone(c, tmp_path):
    _open(c, _stored(tmp_path / "A"))
    gate = threading.Event()
    stop = c._session.runner.stop
    entered = threading.Event()

    def held():
        entered.set()
        assert gate.wait(TIMEOUT)
        stop()

    c._session.runner.stop = held
    ticket = c.switch_close(c.state().batch_session)
    try:
        assert entered.wait(TIMEOUT)
        c._rebuild()
        state = c.state()
        assert state.batch_dir is None and state.switch_carry is not None
    finally:
        gate.set()
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)


def test_a_create_reports_its_ticket_and_the_attach_together(c, tmp_path):
    ticket = c.new_batch(tmp_path / "N", "N", "", None, 600)
    seen = []
    wait_until(c, lambda: seen.append(c.state()) or c.state().lifecycle_finished >= ticket)
    state = c.state()
    assert state.created == Created(ticket, state.batch_session, state.created.attached_at)
    assert state.batch_session == 1 and state.batch_dir == tmp_path / "N"
    assert all(s.created is not None for s in seen if s.lifecycle_finished >= ticket)


def test_a_failed_create_finishes_its_ticket_with_no_created(c, tmp_path):
    folder = _stored(tmp_path / "Taken")  # already holds a manifest
    ticket = c.new_batch(folder, "Taken", "", None, 600)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    assert c.state().created is None and c.state().banner is not None


def test_a_later_job_does_not_erase_the_created_of_an_earlier_ticket(c, tmp_path):
    ticket = c.new_batch(tmp_path / "N", "N", "", None, 600)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    created = c.state().created
    later = c.close_batch()
    wait_until(c, lambda: c.state().lifecycle_finished >= later)
    assert c.state().created == created and c.state().batch_session == 0


def test_the_form_values_apply_over_the_base_and_nothing_else_changes(c, tmp_path):
    base = BatchDefaults(
        dpi=3600,
        infrared=False,
        mode="negative",
        grain_strength=0.7,
        slots=(SlotOrientation(2, 90, True), SlotOrientation(5, 180, False)),
    )
    ticket = c.new_batch(
        tmp_path / "N", "N", "", None, 600, 90, False,
        (SlotOrientation(2, 90, True),),
        export_dir=str(tmp_path / "E"), export_format="png8", base=base,
    )  # fmt: skip
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    saved = json.loads((tmp_path / "N" / MANIFEST_FILE).read_text())["defaults"]
    assert (saved["dpi"], saved["infrared"], saved["mode"], saved["grain_strength"]) == (
        600, False, "negative", 0.7,
    )  # fmt: skip
    assert saved["export_format"] == "png8" and saved["rotation"] == 90
    assert [s["position"] for s in saved["slots"]] == [2, 5]


def test_unedited_rows_keep_base_slots_as_they_are(c, tmp_path):
    base = BatchDefaults(slots=(SlotOrientation(1, 90, False), SlotOrientation(6, 270, True)))
    ticket = c.new_batch(
        tmp_path / "N", "N", "", None, 600, 0, False, (SlotOrientation(1, 90, False),), base=base
    )
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    store = BatchStore.open(tmp_path / "N", readonly=True)
    assert store.snapshot().defaults.slots == base.slots
    store.close()
