# JURA Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Home Assistant integration that shows whether a JURA machine is on, what it needs and how much it made, and brews through one action, without a permanent connection.

**Architecture:** `JuraPresence` turns adverts into on/off. `JuraConnection` opens short, serialized py-jura sessions. Two `DataUpdateCoordinator`s poll through it while the machine is on. Entities only read from those three objects.

**Tech Stack:** Home Assistant 2026.12.3, Python 3.14.2+, py-jura 0.3.0, pytest-homeassistant-custom-component (the release that pins Home Assistant 2026.12.3), ruff, mypy strict.

**Spec:** `docs/2026-12-21-jura-integration-design.md`

## Global Constraints

- Domain `jura`; minimum Home Assistant `2026.12.0`; requirement `py-jura==0.3.0`.
- Until 0.3.0 is on PyPI, point the manifest requirement at the local checkout for testing. Never commit that, and never pip-install py-jura into a Home Assistant environment.
- Never stay connected outside a poll or a drink started from Home Assistant.
- Off after 90 s without adverts or connection. Status poll 60 s, during a drink 2 s, statistics 15 min.
- `has_entity_name`, translation keys for names, states, icons and exceptions. `PARALLEL_UPDATES = 0` for sensors, `1` for the button.
- Schemas use `probatio`, as core does since 2026.12.
- Tooling, CI and ruff/mypy settings copied from `steamvr-lighthouse-hass`. Conventional Commits.

## Review Focus

1. Home Assistant starts while the machine is off: setup must succeed and show the last counts, not "retrying" (Task 5).
2. The J.O.E. app holds the connection: no adverts arrive, so Power goes off. Nothing may raise or log repeatedly (Task 2).
3. A drink is started while a 20 s statistics read is running: it waits for the lock and then brews (Task 6).
4. The machine is switched off or drops out during a drink: tracking ends and the connection is released (Task 6).
5. The first advert has no manufacturer data: the flow runs an active scan instead of aborting (Task 4).

## Files (`custom_components/jura/`)

| File | Responsibility |
|---|---|
| `const.py` | domain, intervals, config keys |
| `presence.py` | on/off from adverts |
| `connection.py` | short, locked py-jura sessions |
| `status.py` | alerts and progress to one status value (pure) |
| `coordinator.py` | both coordinators, runtime data |
| `brewing.py` | start and follow a drink |
| `services.py`, `services.yaml` | `jura.brew` |
| `config_flow.py` | discovery, manual, PIN, reauth |
| `entity.py`, `binary_sensor.py`, `sensor.py`, `button.py`, `diagnostics.py` | platforms |

---

### Task 1: Project skeleton and status logic

**Files:** Create `pyproject.toml`, `hacs.json`, `.gitignore`, `.github/workflows/*`, `manifest.json`, `const.py`, `status.py`, `__init__.py` (docstring only). Test `tests/conftest.py`, `tests/test_status.py`.

**Interfaces:** Produces `class JuraStatus(StrEnum)` with the spec's values in the spec's order, and `def derive_status(alerts: Iterable[Alert], progress: BrewProgress | None = None) -> JuraStatus`.

- [ ] **Step 1:** Create the tooling files. Manifest: `bluetooth: [{"connectable": true, "local_name": "TT214H*"}]`, `config_flow: true`, `dependencies: ["bluetooth_adapters"]`, `integration_type: "device"`, `iot_class: "local_polling"`, `loggers: ["py_jura"]`.
- [ ] **Step 2:** Write the failing tests, parametrized over real `Alert`s from `MACHINES[15084].alerts`:

```python
@pytest.mark.parametrize(("bits", "expected"), [
    ([13, 36, 37], JuraStatus.READY),            # recorded from the idle E8
    ([1], JuraStatus.FILL_WATER),
    ([1, 2], JuraStatus.FILL_WATER),             # most urgent wins
    ([2], JuraStatus.EMPTY_GROUNDS),
    ([3], JuraStatus.EMPTY_TRAY),
    ([0], JuraStatus.INSERT_TRAY),
    ([10], JuraStatus.NO_BEANS),                 # not blocking, still shown
    ([30], JuraStatus.NEEDS_ATTENTION),
    ([12], JuraStatus.STARTING), ([17], JuraStatus.STARTING),  # heating_up, please_wait
])
def test_alerts(bits, expected): ...

@pytest.mark.parametrize(("state", "expected"), [
    (0x39, JuraStatus.STARTING), (0x3C, JuraStatus.BREWING), (0x3E, JuraStatus.DONE),
    (0x25, JuraStatus.BREWING),                  # any other active state
    (0x00, JuraStatus.READY), (0x2A, JuraStatus.READY),
])
def test_progress(state, expected): ...

def test_alert_beats_progress():                 # water runs out during a drink
    assert derive_status([FILL_WATER], BrewProgress(0x3C, 4)) is JuraStatus.FILL_WATER
```

- [ ] **Step 3:** Run `uv run pytest tests/test_status.py`. Expected: FAIL, no module `status`.
- [ ] **Step 4:** Implement `status.py`. No Home Assistant imports.
- [ ] **Step 5:** Run pytest, `ruff check .`, `mypy`. Expected: all pass. Commit `feat: add project skeleton and status logic`.

### Task 2: Presence

**Files:** Create `presence.py`. Test `tests/test_presence.py`, `tests/__init__.py` (helper `inject_advert(hass, manufacturer_data=E8_DATA)` with the recorded E8 advert).

**Interfaces:** Produces `class JuraPresence(hass, address)`: `is_on: bool`; `async_start() -> CALLBACK_TYPE`; `async_add_listener(cb: Callable[[], None]) -> CALLBACK_TYPE`; `connected() -> ContextManager[None]` (counts as presence while open).

- [ ] **Step 1:** Write the failing tests (time moved with `async_fire_time_changed`):

```python
async def test_on_at_first_advert(hass): ...            # is_on False, inject, True, listener called once
async def test_identical_adverts_keep_it_on(hass): ...  # inject every 60 s for 5 min: stays on, no more listener calls
async def test_off_after_90_seconds(hass): ...          # 89 s: on; 91 s: off, listener called
async def test_connection_counts_as_presence(hass): ... # inside connected() for 5 min: on; 91 s after leaving: off
async def test_seen_before_start(hass): ...             # async_last_service_info younger than 90 s: on right after start
async def test_app_holds_connection(hass, caplog): ...  # silence: off, nothing logged above INFO
```

- [ ] **Step 2:** Run them. Expected: FAIL, no module `presence`.
- [ ] **Step 3:** Implement with `bluetooth.async_register_advertisement_callback` and one re-armed `async_call_later`.
- [ ] **Step 4:** Run them. Expected: PASS. Commit `feat: detect whether the machine is on`.

### Task 3: Connection and coordinators

**Files:** Create `connection.py`, `coordinator.py`. Test `tests/test_coordinator.py`; add fixture `machine` to `conftest.py` (patches `custom_components.jura.connection.JuraMachine` with a fake holding the recorded E8 values: total 8737, coffee 7626, cleaning 20 %, filter 30 %, no descaling value).

**Interfaces:**
- Consumes `JuraPresence`, `derive_status`.
- Produces `JuraConnection(hass, entry, presence)` with `session() -> AsyncContextManager[JuraMachine]` (lock, `from_ble_device` with the stored article number and PIN, `presence.connected()`).
- `JuraStatusCoordinator: DataUpdateCoordinator[JuraStatus]`, `JuraStatisticsCoordinator: DataUpdateCoordinator[JuraStatistics]`.
- `@dataclass JuraStatistics: counts: MachineStats; maintenance: MaintenanceStats; info: MachineInfo`.
- `@dataclass JuraRuntimeData: presence, connection, status, statistics`; `type JuraConfigEntry = ConfigEntry[JuraRuntimeData]`.

- [ ] **Step 1:** Write the failing tests:

```python
async def test_polls_only_while_on(hass, machine): ...        # off: 0 sessions in 1 h; on: status and statistics read at once
async def test_intervals(hass, machine): ...                  # 10 min on: 11 status reads, 1 statistics read
async def test_sessions_never_overlap(hass, machine): ...     # both refreshed together: fake asserts max 1 open session
async def test_disconnects_after_every_read(hass, machine): ...
async def test_errors_become_update_failed(hass, machine, caplog): ...
    # JuraError, BleakError, TimeoutError: last_update_success False, logged once over 3 failures, recovers
async def test_rejected_pin_starts_reauth(hass, machine): ... # InvalidPinError: ConfigEntryAuthFailed
```

- [ ] **Step 2:** Run them. Expected: FAIL, modules missing.
- [ ] **Step 3:** Implement. While off, `update_interval` is `None`; a presence listener restores it and requests a refresh. Session timeout: 30 s for status, 90 s for statistics.
- [ ] **Step 4:** Run them. Expected: PASS. Commit `feat: poll status and statistics in short sessions`.

### Task 4: Config flow

**Files:** Create `config_flow.py`, `strings.json`, `translations/en.json`. Test `tests/test_config_flow.py`.

**Interfaces:** Produces entry data `{CONF_ADDRESS: str, CONF_ARTICLE_NUMBER: int, CONF_PIN: str | absent}`, unique ID = address, title = `ARTICLE_NAMES[article]`.

- [ ] **Step 1:** Write the failing tests, each ending in the named result:

```python
async def test_discovery(hass, machine): ...                  # confirm, then entry "E8" with article 15084
async def test_discovery_without_manufacturer_data(hass, machine): ...
    # async_request_active_scan awaited once on confirm, then entry; still nothing: error "cannot_identify"
async def test_unsupported_model(hass): ...                   # abort "not_supported"
async def test_pin_required(hass, machine): ...               # 0x00AC: PIN form; wrong PIN: error "invalid_auth"; right PIN: entry
async def test_malformed_pin(hass, machine): ...              # "12a4": error "invalid_pin", no connection attempt
async def test_cannot_connect_then_recovers(hass, machine): ...
async def test_user_flow(hass, machine): ...                  # lists only unconfigured TT214H devices
async def test_user_flow_no_devices(hass): ...                # abort "no_devices_found"
async def test_already_configured(hass): ...
async def test_reauth(hass, machine): ...                     # new PIN stored, abort "reauth_successful"
```

- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Connect only after the user confirms, with a 45 s limit.
- [ ] **Step 4:** Run them with coverage. Expected: PASS, `config_flow.py` at 100 %. Commit `feat: add config flow`.

### Task 5: Setup, entities and diagnostics

**Files:** Modify `__init__.py`. Create `entity.py`, `binary_sensor.py`, `sensor.py`, `button.py`, `diagnostics.py`, `icons.json`. Test `tests/test_init.py`, `test_binary_sensor.py`, `test_sensor.py`, `test_button.py`, `test_diagnostics.py` with snapshots.

**Interfaces:** Consumes `JuraRuntimeData`. Unique IDs `{address}_{key}` with keys `power`, `status`, `total_drinks`, `cleaning_remaining`, `filter_remaining`, `descaling_remaining`, `switch_off`, `count_{product.name.lower()}`.

- [ ] **Step 1:** Write the failing tests:

```python
async def test_setup_while_machine_is_off(hass, machine): ... # entry LOADED, power off, status unavailable
async def test_unload(hass, machine): ...                     # no timers or callbacks left
async def test_default_entities(hass, machine): ...           # exactly 6 enabled on the E8
async def test_descaling_appears_when_reported(hass, machine): ...
async def test_descaling_restored_while_off(hass, machine): ...  # in the entity registry: created at setup with its last value
async def test_counts_survive_switch_off_and_restart(hass, machine): ...  # 8737 kept in both cases
async def test_count_never_drops_to_zero_on_failed_read(hass, machine): ...
async def test_switch_off_button(hass, machine): ...          # shutdown() called; unavailable while off; failure: HomeAssistantError
async def test_diagnostics(hass, machine, snapshot): ...      # address, serial and machine number, PIN redacted
```

- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Counts and percentages use `RestoreSensor` and ignore coordinator availability; a fresh reading replaces the restored value. Power, Status and the button restore nothing. Descaling is created when first reported, or at setup if the entity registry already has it. Total drinks: `TOTAL_INCREASING`. Percentages: diagnostic. Per-drink counts: disabled by default. The device gets model, article number and, after the first statistics read, both firmware versions.
- [ ] **Step 4:** Run everything. Expected: PASS. Commit `feat: add entities and diagnostics`.

### Task 6: Brewing

**Files:** Create `brewing.py`, `services.py`, `services.yaml`. Modify `__init__.py` (`async_setup`), `strings.json`. Test `tests/test_brew.py`.

**Interfaces:** Consumes `JuraConnection.session()`, both coordinators. Produces `async def async_brew(entry: JuraConfigEntry, product: Product, options: BrewOptions) -> None`.

- [ ] **Step 1:** Write the failing tests, all through `hass.services.async_call(DOMAIN, "brew", ...)`:

```python
async def test_defaults(hass, machine): ...                   # brew(Product.CAPPUCCINO) with every option None
async def test_all_options(hass, machine): ...                # strength=6, water_ml=60, milk_ml=14, temperature=HIGH
async def test_unsupported_product(hass, machine): ...        # mocaccino: ServiceValidationError, no session opened
async def test_value_out_of_range(hass, machine): ...         # strength 11: ServiceValidationError, no session opened
async def test_machine_off(hass, machine): ...                # HomeAssistantError "machine_off"
async def test_machine_blocked(hass, machine): ...            # MachineBlockedError: message names "fill water"
async def test_returns_before_drink_is_done(hass, machine): ...
async def test_status_follows_drink(hass, machine): ...       # starting, brewing, done; disconnected; statistics refreshed
async def test_waits_for_running_statistics_read(hass, machine): ...
async def test_connection_lost_during_drink(hass, machine): ...  # tracking ends, session closed, next poll works
async def test_second_drink_while_brewing(hass, machine): ... # HomeAssistantError "already_brewing"
async def test_stuck_progress_ends_after_5_minutes(hass, machine): ...
async def test_unload_during_drink(hass, machine): ...        # task cancelled, disconnected
```

- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. A config-entry background task owns the session. It signals acceptance through a future, then reads progress every 2 s and pushes it with `async_set_updated_data`. Finished means `DONE`, or idle after the drink was active. Idle in the first 20 s means it has not started yet. The normal status poll returns the current value while a drink is followed.
- [ ] **Step 4:** Run everything. Expected: PASS. Commit `feat: add brew action`.

### Task 7: Documentation and quality check

**Files:** Create `README.md`, `quality_scale.yaml`. Test: hassfest and full suite.

- [ ] **Step 1:** README: supported models and what was tested, installation, removal, entities, `jura.brew` with a dashboard button example, limits (alerts up to a minute late, no switch-on, blocked while the app is connected), troubleshooting.
- [ ] **Step 2:** `quality_scale.yaml`: every rule `done`, `todo` or `exempt` with a reason. `test-before-setup` is exempt because the machine is normally off when Home Assistant starts.
- [ ] **Step 3:** Run `uv run pytest`, `ruff check .`, `ruff format --check .`, `mypy`, and hassfest from the core checkout. Expected: all pass, coverage at least 95 %. Commit `docs: add README and quality scale`.

### Task 8: Try it on the real machine

Each step needs the user's go-ahead: it changes their Home Assistant.

- [ ] **Step 1:** Run it in the local development instance against a fake machine: flow, entities, action, translations.
- [ ] **Step 2:** On the home instance, note the three utility meters, remove the old integration, install this one, and point the meters at the new total.
- [ ] **Step 3:** With the user at the machine: switch on (Power within 30 s, counts within 60 s), empty the water tank (Status within 70 s), brew one drink with `jura.brew`, connect the app between polls, switch off (Power off within 100 s).
- [ ] **Step 4:** Restore the pinned `py-jura==0.3.0`, fix what was found with a test first, then ask before creating the GitHub repository.
