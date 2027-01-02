"""The second step of ELI's start: how the chosen model fits this computer. It shows the loader's own plan for the choices
on the page (eli/core/load_plan) in plain words, the choices most people want, and every other one under Advanced."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QCheckBox, QDoubleSpinBox, QFrame, QGridLayout, QLabel, QProgressBar, QSpinBox, QVBoxLayout,
                               QWidget)

from eli.core.load_plan_words import Said, say
from eli.gui import design
from eli.gui.panels.gpu_pack import GpuPackRow
from eli.gui.widgets import background
from eli.gui.widgets.rows import Choice, Chooser, Fold, QuietWheel, Rows, row
from eli.utils.log import get_logger

log = get_logger(__name__)

_MOST = 2_147_483_647   # a QSpinBox holds no more
_ENV = ("ELI_FORCE_CTX", "ELI_RAM_BUDGET_PERCENT", "ELI_FIT_PRIORITY", "ELI_GPU_DEVICES", "ELI_GGUF_TENSOR_SPLIT",
        "ELI_CTX_FRACTION", "ELI_TARGET_BATCH", "ELI_VRAM_RESERVE_MB", "ELI_FORCE_GPU_LAYERS", "ELI_MOE_EXPERT_OFFLOAD",
        "ELI_MODEL_TRAIN_CTX")


def _saved() -> Dict[str, Any]:
    from eli.core.runtime_settings import load_settings
    return load_settings() or {}


def _number(name: str, setting: Any, default: float) -> float:
    """The environment's figure, else the setting's, else `default`; one that is no number above 0 is passed over."""
    for value in (os.environ.get(name), setting):
        try:
            if float(value) > 0:
                return float(value)
        except (TypeError, ValueError):
            continue
    return default


def _box(low: int, high: int, value: float, step: int, *, zero: str = "", suffix: str = "") -> QSpinBox:
    made = QSpinBox()
    made.setRange(low, high)
    made.setSingleStep(step)
    made.setSuffix(suffix)
    if zero:
        made.setSpecialValueText(zero)
    made.setValue(int(value))
    return made


def _cards_here() -> List[Dict[str, Any]]:
    """The graphics cards to offer: the engine's own list and order when it has one, else what detection found, marked as
    not usable until the engine for them is installed."""
    from eli.core import load_plan
    from eli.core.gpu_pack_runtime import try_activate_gpu_pack
    try_activate_gpu_pack(verify=True)
    found = load_plan.devices()
    if found:
        return [{"index": d.index, "name": d.description or d.name, "free_mb": d.free_mb, "total_mb": d.total_mb,
                 "usable": True} for d in found]
    from eli.core.hardware_profile import detect_hardware
    return [dict(g, usable=False) for g in (detect_hardware().gpus or [])]


def _machine_words() -> str:
    """This computer in a line or two, and what other programs hold of its graphics memory."""
    from eli.core.hardware_profile import describe_vram_holders, detect_hardware, vram_holders
    hw = detect_hardware(force=True)
    said = [f"{hw.cpu_threads} processor threads, {hw.ram_gb:.1f} GB of memory ({hw.available_ram_gb:.1f} GB free)."]
    for g in hw.gpus or []:
        total, free = float(g.get("total_mb") or 0) / 1024, float(g.get("free_mb") or 0) / 1024
        said.append(f"{g.get('name') or 'Graphics card'}: " + (
            "shares the computer's memory." if g.get("integrated", hw.gpu_integrated) else f"{free:.1f} of {total:.1f} GB free."))
    held = describe_vram_holders(vram_holders(), total_mb=hw.total_vram_mb) if hw.has_gpu else ""
    if held:
        said.append(f"Other programs hold: {held}.")
    return " ".join(said)


def _plan(generation: int, model_path: str, overrides: Dict[str, Any], superseded) -> Optional[Tuple[int, Said, Any]]:
    """The loader's own plan for the page's choices, in words, with each card's share of the layers; None when a newer
    choice overtook it. The engine simulates the load, a second or two, so it is made beside the window."""
    from eli.cognition.gguf_inference import load_request
    from eli.cognition.model_load_diagnostics import cannot_run
    from eli.core import load_plan
    from eli.core.hardware_profile import system_ram_gib
    shares = None
    try:
        why = cannot_run(model_path)
        with load_plan.stop_when(superseded):
            plan = None if why else load_plan.plan(load_request(model_path, **overrides))
        if why:
            said = Said("This model cannot run on this ELI", [why], good=False)
        elif plan is None:
            said = Said("It loads with the settings as given",
                        ["The list of its parts in the model file could not be read, so how it fits is not known."])
        else:
            said = say(plan, system_ram_gib()[1])
            split = [float(x) for x in (plan.tensor_split or [])]
            shares = [x / sum(split) for x in split] if sum(split) > 0 else None
    except load_plan.PlanningStopped as gone:
        log.debug("load plan preview given up: %s", gone)
        return None
    except Exception as exc:   # noqa: BLE001 - said on the page
        log.debug("load plan preview failed", exc_info=True)
        said = Said("How it fits could not be worked out", [f"{exc}"], good=False)
    return generation, said, shares


class PlanCard(QFrame):
    """What loading the model will take: a headline, a few lines, and a bar for each card and for the memory."""

    def __init__(self):
        super().__init__()
        self.setObjectName("eliRow")
        column = QVBoxLayout(self)
        column.setContentsMargins(18, 14, 18, 14)
        column.setSpacing(8)
        self.model, self.headline, self.lines = QLabel(""), QLabel(""), QLabel("")
        self.model.setStyleSheet(f"color: {design.MUTED};")
        for label in (self.model, self.headline, self.lines):
            label.setWordWrap(True)
            column.addWidget(label)
        self._bars = QWidget()
        self._grid = QGridLayout(self._bars)
        self._grid.setContentsMargins(0, 4, 0, 0)
        self._grid.setColumnStretch(1, 1)
        column.addWidget(self._bars)

    def head(self, text: str, colour: str = design.TEXT) -> None:
        self.headline.setText(text)
        self.headline.setStyleSheet(f"font-size: x-large; font-weight: 700; color: {colour};")

    def say(self, said: Said) -> None:
        self.head(said.headline, design.TEXT if said.good else design.WARN)
        self.lines.setText("\n".join(said.lines))
        while self._grid.count():
            self._grid.takeAt(0).widget().deleteLater()
        for i, (name, taken, free) in enumerate(said.holds):
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setFixedHeight(self.fontMetrics().height() // 2)
            bar.setRange(0, 1000)
            bar.setValue(int(1000 * min(1.0, taken / free)) if free else 1000)
            figures = QLabel(f"{taken:.1f} of {free:.1f} GB free")
            figures.setStyleSheet(f"color: {design.SUBTLE};")
            for at, widget in enumerate((QLabel(name), bar, figures)):
                self._grid.addWidget(widget, i, at)


class LoadFit(Rows):
    """`plan_for(path)` names the model. `put()` hands the page's choices to the loader, `save()` keeps them, and
    `put_back()` undoes what planning them put in the environment."""

    def __init__(self):
        super().__init__()
        self._before = {name: os.environ.get(name) for name in _ENV}
        self.model_path, self._ctx_typed, self._generation, self._over = "", False, 0, False
        self._cards: Optional[List[tuple]] = None
        s = _saved()
        self._saved_cards = {"gpu_devices": str(s.get("gpu_devices") or ""), "tensor_split": str(s.get("tensor_split") or "")}
        self.plan = PlanCard()

        from eli.core.hardware_profile import fit_priority
        self.fit_priority = Choice([("Balanced", "balanced"), ("Fast replies", "max_gpu"), ("Long texts", "max_ctx")],
                                   str(os.environ.get("ELI_FIT_PRIORITY") or s.get("fit_priority") or fit_priority()
                                       ).strip().lower().replace("-", "_"))
        self.run_on = Choice([("Automatic", "auto"), ("Processor only", "cpu")],
                             str(s.get("compute_mode") or "auto").lower())
        self.ctx = _box(0, _MOST, 0, 2048, zero="As much as fits", suffix=" tokens")
        from eli.core.runtime_settings import DEFAULTS
        self.batch = _box(1, _MOST, _number("ELI_TARGET_BATCH", s.get("batch_size"), DEFAULTS["batch_size"]), 16)
        self.initial_batch = self.batch.value()
        self.gpu_pack = GpuPackRow()
        self.gpu_pack.changed.connect(self._engine_changed)
        self.machine = row("This computer", "Reading it…")
        page = [self.plan,
                row("What matters most", "Balanced keeps how much it reads at once and gives up speed first. Fast replies fills the "
                    "graphics card first. Long texts lets part of the model go to memory to read more at once.", self.fit_priority),
                row("Where it runs", "Automatic uses your graphics card when there is one ELI can use, and the processor for the rest.",
                    self.run_on),
                row("How much it reads at once (context)", "The talk, your files and what ELI remembers share it. More takes more memory. A "
                    "figure you set is kept for this model.", self.ctx),
                row("Tokens read in one go (batch)", "Larger reads a long prompt faster and takes more graphics memory.", self.batch),
                self.gpu_pack, self.machine, Fold("Advanced", lambda: self._advanced)]
        self._advanced = self._more(s)
        self.show_rows(page)
        self._wheel = QuietWheel(self)
        self._wheel.watch(self.widget())
        self._wheel.watch(self._advanced)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(600)
        self._timer.timeout.connect(self._start_plan)
        for choice in (self.fit_priority, self.run_on, self.split, self.experts):
            choice.currentIndexChanged.connect(self._changed)
        for box in (self.batch, self.ram, self.reserve, self.fraction, self.trained):
            box.valueChanged.connect(self._changed)
        self.ctx.valueChanged.connect(self._typed_ctx)

    def _more(self, s: Dict[str, Any]) -> QWidget:
        """What most people never need to touch."""
        from eli.core.hardware_profile import (RAM_BUDGET_PERCENT_DEFAULT, RAM_BUDGET_PERCENT_MAX, RAM_BUDGET_PERCENT_MIN,
                                               vram_reserve_mb)
        made = QWidget()
        column = QVBoxLayout(made)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        self._card_box = QWidget()
        self._card_grid = QGridLayout(self._card_box)
        self._card_grid.setContentsMargins(0, 0, 0, 0)
        self._card_row = row("Graphics cards", "Take the tick off a card to keep the model off it.", self._card_box)
        self._card_row.hide()
        self.split = Choice([("Automatic", "auto"), ("By hand", "manual")])
        self._split_row = row("Share between the cards", "Automatic fills each card to its free memory. By hand, the shares set above "
                              "are used; the plan shows what each card will hold.", self.split)
        self._split_row.hide()
        self.experts = Chooser()
        for words, data in (("Only what does not fit", "auto"), ("All of them (slower)", "all"), ("None: split by layers", "off")):
            self.experts.addItem(words, data)
        self.experts.setCurrentIndex(max(0, self.experts.findData(
            str(os.environ.get("ELI_MOE_EXPERT_OFFLOAD") or s.get("moe_expert_offload") or "auto").lower())))
        self.ram = _box(RAM_BUDGET_PERCENT_MIN, RAM_BUDGET_PERCENT_MAX,
                        _number("ELI_RAM_BUDGET_PERCENT", s.get("ram_budget_percent"), RAM_BUDGET_PERCENT_DEFAULT), 5, suffix=" %")
        self.reserve = _box(0, _MOST, vram_reserve_mb(), 128, zero="Measured", suffix=" MB")
        self.fraction = QDoubleSpinBox()
        self.fraction.setRange(0.10, 0.95)
        self.fraction.setSingleStep(0.05)
        self.fraction.setValue(_number("ELI_CTX_FRACTION", 0, 0.9))
        self.trained = _box(0, _MOST, _number("ELI_MODEL_TRAIN_CTX", 0, 0), 2048, zero="As the file says", suffix=" tokens")
        self.technical = row("The loader's own words", "Nothing planned yet.")
        for one in (self._card_row, self._split_row,
                    row("Experts kept in memory", "For models made of many experts (mixture of experts). Those that do not fit the "
                        "graphics card run on the processor; keeping all of them there leaves the most room for reading more at once.",
                        self.experts),
                    row("Memory the model may use", "Of the computer's free memory.", self.ram),
                    row("Graphics memory kept free", "Beyond what the model takes. Measured: what the engine was seen to need beside a "
                        "load on each card.", self.reserve),
                    row("Share of what the model was trained to read", "What \"As much as fits\" aims for at most.", self.fraction),
                    row("What the model was trained to read", "Only for a file that names it wrongly.", self.trained),
                    self.technical):
            column.addWidget(one)
        return made

    def read_machine(self, engine: bool = True) -> None:
        """The cards and the memory as they are now, and the engine too unless it has just said how it is."""
        if engine:
            self.gpu_pack.look()
        background.start(_machine_words, self._show_machine)
        background.start(_cards_here, self._show_cards)

    def _engine_changed(self) -> None:
        self.run_on.choose("auto" if str(_saved().get("compute_mode") or "auto") != "cpu" else "cpu")
        self._cards = None
        self.read_machine(engine=False)

    def _show_machine(self, said: Any) -> None:
        self.machine.about.setText(said if isinstance(said, str) else f"It could not be read ({said.get('__error__')}).")

    def _show_cards(self, cards: Any) -> None:
        if not isinstance(cards, list):
            log.debug("graphics cards not listed: %s", cards)
            return
        while self._card_grid.count():
            self._card_grid.takeAt(0).widget().deleteLater()
        ticked = {int(x) for x in self._saved_cards["gpu_devices"].split(",") if x.strip().isdigit()}
        shares = [x for x in self._saved_cards["tensor_split"].split(",") if x.strip()]
        by_hand = len(shares) == len(cards) > 1
        self._cards = []
        for at, g in enumerate(cards):
            on = QCheckBox(f"{g['name']} ({float(g.get('free_mb') or 0) / 1024:.1f} of {float(g.get('total_mb') or 0) / 1024:.1f} GB free)"
                           + ("" if g.get("usable") else ", needs the graphics engine"))
            on.setChecked(not ticked or int(g["index"]) in ticked)
            on.setEnabled(bool(g.get("usable")))
            share = _box(1, 100, float(shares[at]) * 100 if by_hand else 100 / len(cards), 5, suffix=" %")
            self._card_grid.addWidget(on, at, 0)
            self._card_grid.addWidget(share, at, 1)
            self._cards.append((int(g["index"]), on, share))
            on.toggled.connect(self._changed)
            share.valueChanged.connect(self._changed)
        self._wheel.watch(self._card_box)
        self._card_row.setVisible(bool(cards))
        self._split_row.setVisible(len(cards) > 1)
        if by_hand:
            self.split.choose("manual")
        self._changed()

    def cards(self) -> Dict[str, Any]:
        """The cards chosen as the loader reads them: gpu_devices ("" for every card), tensor_split ("" for its own
        split), cpu_only when none is ticked. As saved while they are not read yet."""
        if self._cards is None:
            return {**self._saved_cards, "cpu_only": False}
        usable = [c for c in self._cards if c[1].isEnabled()]
        ticked = [c for c in usable if c[1].isChecked()]
        split = ""
        if len(ticked) > 1 and self.split.currentData() == "manual":
            total = float(sum(share.value() for _i, _on, share in ticked))
            split = ",".join(f"{share.value() / total if on.isChecked() else 0.0:.3f}" for _i, on, share in usable)
        return {"gpu_devices": "" if len(ticked) == len(usable) else ",".join(str(i) for i, _on, _share in ticked),
                "tensor_split": split, "cpu_only": bool(usable) and not ticked}

    def plan_for(self, model_path: str) -> None:
        """The model to fit. How much it reads at once is the figure kept for it, unless one was typed here."""
        first, self.model_path = not self.model_path, str(model_path or "")
        if not self._ctx_typed:
            s, name = _saved(), Path(self.model_path).name
            kept = int(s.get("n_ctx") or 0) if name and Path(str(s.get("n_ctx_model") or "")).name == name else 0
            self.ctx.blockSignals(True)
            self.ctx.setValue(int(_number("ELI_FORCE_CTX", kept, 0)) if first else kept)
            self.ctx.blockSignals(False)
        self._changed()

    def _typed_ctx(self, _value: int) -> None:
        self._ctx_typed = True
        self._changed()

    def _changed(self, *_: Any) -> None:
        by_hand = self.split.currentData() == "manual"
        for _i, on, share in self._cards or []:
            share.setEnabled(by_hand and on.isEnabled())
            share.setVisible(len(self._cards) > 1)
        if not self._over:
            self._timer.start()

    def put(self) -> None:
        """The choices where the loader reads them, for this run of ELI."""
        chosen, cpu = self.cards(), self.run_on.currentData() == "cpu"
        for name, value in {"ELI_FORCE_CTX": self.ctx.value(), "ELI_RAM_BUDGET_PERCENT": self.ram.value(),
                            "ELI_FIT_PRIORITY": self.fit_priority.currentData(), "ELI_GPU_DEVICES": chosen["gpu_devices"],
                            "ELI_GGUF_TENSOR_SPLIT": chosen["tensor_split"], "ELI_CTX_FRACTION": round(self.fraction.value(), 2),
                            "ELI_TARGET_BATCH": self.batch.value(), "ELI_VRAM_RESERVE_MB": self.reserve.value(),
                            "ELI_FORCE_GPU_LAYERS": "0" if cpu else "", "ELI_MOE_EXPERT_OFFLOAD": self.experts.currentData(),
                            "ELI_MODEL_TRAIN_CTX": self.trained.value()}.items():
            if value:
                os.environ[name] = str(value)
            else:
                os.environ.pop(name, None)

    def _stop_planning(self) -> None:
        """The page is left: a reading that arrives later must not put its choices in the environment again."""
        self._over = True
        self._timer.stop()
        self._generation += 1

    def put_back(self) -> None:
        self._stop_planning()
        for name, value in self._before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def save(self) -> None:
        for box in (self.ctx, self.batch, self.ram, self.reserve, self.fraction, self.trained):
            box.interpretText()
        self._stop_planning()
        self.put()
        chosen, cpu = self.cards(), self.run_on.currentData() == "cpu"
        from eli.core.runtime_settings import update_settings
        update_settings(n_ctx_model=Path(self.model_path).name if self.ctx.value() else "", ram_budget_percent=self.ram.value(),
                        fit_priority=self.fit_priority.currentData(), gpu_devices=chosen["gpu_devices"],
                        tensor_split=chosen["tensor_split"], compute_mode="cpu" if cpu else "auto",
                        moe_expert_offload=self.experts.currentData(), **({"n_gpu_layers": 0} if cpu else {}))

    def _start_plan(self) -> None:
        path = Path(self.model_path) if self.model_path else None
        self.plan.model.setText(path.name if path else "")
        if path is None or not path.is_file():
            self.plan.head("Choose a model first")
            self.plan.lines.setText("")
            return
        chosen = self.cards()
        self.put()
        overrides = {"n_ctx": self.ctx.value(), "n_batch": self.batch.value(), "fit_priority": self.fit_priority.currentData(),
                     "gpu_devices": chosen["gpu_devices"], "tensor_split": chosen["tensor_split"],
                     "cpu_only": chosen["cpu_only"] or self.run_on.currentData() == "cpu", "as_if_unloaded": True,
                     **({"batch_typed": True} if self.batch.value() != self.initial_batch else {})}
        self._generation += 1
        now, model = self._generation, self.model_path
        self.plan.head("Working out how it fits…", design.MUTED)
        background.start(lambda: _plan(now, model, overrides, lambda: now != self._generation), self._show_plan)

    def _show_plan(self, came: Any) -> None:
        if not isinstance(came, tuple) or came[0] != self._generation:
            return
        _now, said, shares = came
        self.plan.say(said)
        self.technical.about.setText(said.technical or said.headline)
        if shares and self.split.currentData() != "manual":
            for (_i, _on, share), part in zip(self._cards or [], shares):
                share.blockSignals(True)
                share.setValue(int(round(part * 100)))
                share.blockSignals(False)
