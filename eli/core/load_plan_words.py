"""A load plan in plain words, for the window ELI starts with: where the model runs, how much it reads at once, what each
card and the memory will hold, and what would make it faster. The loader's own line, for the log, is Plan.describe()."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Tuple

LETTERS_IN_A_WORD = 5.7   # English, its space with it


@dataclass
class Said:
    headline: str
    lines: List[str] = field(default_factory=list)
    holds: List[Tuple[str, float, float]] = field(default_factory=list)   # a card or the memory, GB taken, GB free
    good: bool = True
    technical: str = ""   # the loader's own line and notes


def words_in(tokens: int) -> int:
    """About how many words `tokens` hold, to two figures."""
    from eli.cognition.context_budget import CHARS_PER_TOKEN
    words = int(tokens * CHARS_PER_TOKEN / LETTERS_IN_A_WORD)
    return int(round(words, 2 - len(str(words)))) if words else 0


def _cards(p) -> List[Tuple[str, float, float]]:
    out = []
    for d in p.devices:
        used = p.use_mb.get(d.index)
        if used and (not p.tensor_split or p.tensor_split[d.index] > 0):
            name = d.description or d.name
            twins = sum((o.description or o.name) == name for o in p.devices) > 1
            out.append((f"{name} ({d.index + 1})" if twins else name, used / 1024, d.free_mb / 1024))
    return out


def say(p, free_ram_gb: float = 0.0) -> Said:
    if p.cannot_open or p.cannot_fit:
        why = [str(n)[:1].upper() + str(n)[1:] for n in p.notes[-1:]]
        return Said("This model cannot be loaded here", why, good=False, technical="\n".join(p.notes))
    cards = [] if p.cpu_only or p.n_gpu_layers == 0 else _cards(p)
    which = "your graphics card" if len(cards) < 2 else f"your {len(cards)} graphics cards"
    whole = p.n_gpu_layers < 0 or p.layers_on_gpu >= p.blocks
    lines = []
    if not cards:
        headline = "Runs on the processor"
        lines.append("It does not fit beside what the graphics card holds now, so replies are slower." if p.devices and not p.cpu_only
                     else "No graphics card takes part, so replies are slower.")
    elif p.experts_in_ram:
        headline = f"Runs on {which}, with part of the model in memory"
        lines.append("Replies are slower than from a model that fits the graphics memory whole.")
    elif whole:
        headline = f"Fits whole on {which}"
        lines.append("The fastest way this computer can run it.")
    else:
        headline = f"Runs partly on {which}, partly on the processor"
        lines.append(f"{p.layers_on_gpu} of its {p.blocks} layers fit the graphics memory; the rest is slower.")
    reads = f"Reads about {words_in(p.n_ctx):,} words at once ({p.n_ctx:,} tokens): the talk, your files and what it remembers."
    wanted = int((p.asked or {}).get("n_ctx") or 0)
    if wanted > p.n_ctx:
        reads += f" You asked for {wanted:,} tokens; this is the most that fits."
    lines.append(reads)
    if p.faster_ctx:
        lines.append(f"Reading less at once ({p.faster_ctx:,} tokens) puts more of the model on {which} and makes replies faster.")
    if p.reads_from_disk:
        lines.append("It needs more memory than is free, so parts are read from the disk for every reply: very slow. A smaller "
                     "model, or a smaller file of this one, fits.")
    holds = list(cards)
    if not cards or p.experts_in_ram or not whole:
        from eli.core.mem_units import file_size_gib
        in_memory = p.host_mb / 1024 or (0.0 if cards else file_size_gib(p.model_path))
        if in_memory:
            holds.append(("Memory", in_memory, free_ram_gb))
    return Said(headline, lines, holds, good=not p.reads_from_disk, technical="\n".join([p.describe(), *p.notes]))
