# Bundles

A bundle is a separate ELI application, specialised for one field, that runs on ELI v3's core in a
window of its own. ELI Legal was the first, ELI VR the second, ELI Creation Station the third and ELI CAx the
fourth; others (Healthcare, Finance) are meant to follow the same contract. The code is in `eli/bundles/`.

## How they connect

Each of them runs without ELI v3, and ELI v3 runs without any of them. Where ELI v3 is installed too, this is what passes
between them:

```mermaid
flowchart LR
    U([You]) --> E[ELI v3<br/>chat, voice, memory, tasks]
    E -->|asks for work,<br/>follows and stops it| CS[ELI Creation Station<br/>pictures, music, video, games]
    E -->|asks for work,<br/>follows and stops it| CX[ELI CAx<br/>flow studies]
    CS -->|what was made| SH[(shared memory<br/>one database for each add-on)]
    CX -->|what was solved| SH
    SH --> E
    E -->|rooms, feeling, voice| VR[ELI VR<br/>ELI's rooms in a headset]
    VR -->|where you are,<br/>what happened there| E
    E -.->|model and graphics engine| LG[ELI Legal<br/>governed case preparation]
    LG -.->|a way of working you chose,<br/>never anything of a matter| SH
```

Work ELI asks for goes through `eli/bundles/work.py`, what an add-on tells ELI through `eli/bundles/shared_memory.py`, and
ELI VR's rooms through `eli/world/`. What an add-on did while ELI was closed waits with the add-on and is told when both are
next open.

## Opening one

| How | What happens |
|---|---|
| Start ELI with one or more bundles installed | ELI asks: ELI v3, or one of the bundles. Tick "Always open this" to skip the question; `eli --choose` asks again, `eli --no-bundles` never asks |
| `eli --bundle legal` | Opens ELI Legal in place of ELI v3's window |
| `eli --bundle vr` | Opens ELI VR, with ELI's local server answering for it |
| `eli --bundles` | Lists the bundles installed, how each was found, and whether the licence allows it |
| Bundles menu in ELI v3's window | Every official bundle with what it takes here: open it, enter its licence key, get it (find a downloaded copy, or its download page where it has one), or "coming" for one not released yet |

The remembered choice is the `startup_target` setting: `ask` (the default), `eli`, or `bundle:<id>`.

ELI VR, ELI Legal and the bundles to come are upgrades to ELI v3, and a person starting their own
ELI v3 is told which they have (`eli.bundles.offers()`): the menu and the start-up question list every
official bundle, the ones that cannot be opened here greyed with why. A bundle's edition manifest says
whether it ships as an application of its own (`"app"`: the files it ships as, and a download page if it
has a public one); ELI v3 finds such a copy left on the desktop, in Downloads or in an applications
folder (`find_installed`) without its being registered, and `register_program` puts one pointed to by
hand on the list.

## How a bundle makes itself known

| Kind | How it is found | Runs |
|---|---|---|
| In-process | A package installed in ELI v3's Python environment that advertises itself in the `eli.bundles` entry-point group | Inside ELI v3's process, so it can use ELI v3's loaded model and its settings |
| External | A separately installed program that wrote `<id>.json` into a `bundles` folder of ELI v3's data (`~/.local/share/ELI_v3/bundles`, or `$ELI_DATA_DIR/bundles`) | As its own program, with its own settings |

`ELI_EXTRA_BUNDLES=module:attr` adds an in-process bundle from a source checkout on the path, for
development.

## The contract (version 1)

An in-process bundle's entry point gives a dict, or a function returning one:

```python
{
    "contract": 1,
    "id": "legal",                  # letters, digits, - and _
    "title": "ELI Legal",
    "summary": "…",
    "version": "0.5.0",
    "edition": "legal",             # the licence edition it belongs to
    "icon": "/path/to/icon.png",
    "launch": "eli_legal.bundle:launch",
    "needs": ["server"],            # optional, see below
}
```

`launch(argv, *, host)` opens the bundle and returns an exit code. `host` carries `name`, `version`
and `root`. An external registration has the same fields with `"command": [program, args…]` in
place of `launch`.

## A bundle that is not a Python program

ELI Legal runs inside ELI v3's process and calls the model directly. ELI VR is a Godot application:
it cannot, so it reaches the core over ELI's local server (the world feed, speech in, chat, speech
out). A bundle like that says `"needs": ["server"]`, and before it starts ELI makes sure the server
is answering:

- If ELI's server is already running, that one is used and left running.
- Otherwise one is started in this process, on `127.0.0.1` only, and stopped when the bundle closes.
- The bundle is told the port: `host["api_port"]` for an in-process bundle, the `ELI_API_PORT`
  environment variable for an external one.
- If the port is held by another program, or the server cannot start, the bundle still opens and
  says ELI is not there.

While ELI's window is open and such a bundle is installed, that server answers all along
(`core_server.keep_for_products`), so a bundle opened from its own icon finds this ELI and the model it has loaded.

ELI Creation Station and ELI CAx tell ELI of the work done in them (`/v1/bundles/<id>/shared`). Each notes what it has
told; what was made while ELI was closed is told the next time both are open, under the day it was made
(`at`), and so is what was made before ELI was installed. Nothing made while sharing is off is told.

From the Bundles menu such a bundle is started through `eli --bundle <id>` in a process of its own,
so the same happens there. The code is `eli/bundles/core_server.py`.

## Work ELI can ask a bundle to do

"Solve the office study in CAx" or "write posts about our spring sale in Creation Station" is work of the bundle's, asked
of ELI. A bundle lists what it can be asked for in its description, and how it is started for it:

```python
    "work": [{
        "id": "solve",                       # the action is <BUNDLE>_<WORK>: CAX_SOLVE
        "about": "Mesh and solve a flow study in CAx",
        "say": ["solve the office study in CAx"],
        "takes": {"study": "the study's name or its folder"},   # each detail in a person's words; listed words are a choice
        "needs": ["study"],                  # what it cannot do without: ELI asks for it
        "many": [],                          # those that hold a list
        "reads": False,                      # True: it only reads, so a question may ask for it
    }],
    "work_command": ["/path/to/eli-cax", "work"],   # not needed in-process: eli --bundle <id> work FILE
```

Each piece of work becomes an action of ELI's while the bundle is here, like any it has of its own: a request, a plan and
what ELI learns from how its actions go all reach it. With no bundle that offers work, ELI's actions are the same as ever.
Keep `about` to a few words: every one is read by the model with each request. The model picks the action, and then reads its details from the message with what each means in front of it.

ELI starts the command with one file more, as a background job that can be asked about ("how is it going?"), stopped
("cancel job 3") and is told when it ends:

```json
{"do": "solve", "args": {"study": "office"}, "report": "<a file the work writes to>"}
```

The work writes one JSON object a line to the report: `{"progress": 0.4, "stage": "Solving"}` as it goes, and last
`{"said": "what came of it", "files": ["…"]}` or `{"error": "why not"}`. It is stopped, with everything it started, when it
is cancelled or ELI closes. It needs the same licence as opening the bundle does, and the bundle checks its own besides.

| Bundle | Work |
|---|---|
| ELI Creation Station | a picture, posts, music, a sound, a video advert, a browser game |
| ELI CAx | make a study from a ready-made one, mesh and solve it, read its results |
| ELI Legal | none: its matters are its own, and ELI does not ask for work there even if a description offers it |
| ELI VR | none this way: it is ELI's rooms, and ELI works in them through its world feed |

The code is `eli/bundles/work.py`. Each bundle does the same work from a terminal without ELI.

## The bundles

| Bundle | Id | What it is | Its side of the contract |
|---|---|---|---|
| ELI Legal | `legal` | Governed case preparation, in a window of its own | `eli_legal.bundle` |
| ELI VR | `vr` | ELI's rooms as places to stand in, in a headset or on a monitor | `eli_vr.bundle`, and `needs: ["server"]` |
| ELI Creation Station | `creation` | Platform content, images, video, games and code, with ELI beside the creator | `eli_creation.bundle` |
| ELI CAx | `cax` | Guided engineering flow studies (Gmsh meshing, OpenFOAM solving, checked results, a report), with ELI beside the engineer | `eli_cax.eli.bundle`, and `needs: ["server"]` |

Each also has an edition pack under `eli/editions/`.

A bundle keeps its data in its own folder, never in ELI v3's.

## Licensing

Each official bundle is a **separate product**, bought separately, with its own licence key and its
own schedule of terms (`docs/eula/bundles/`). An ELI v3 key does not open a bundle, and a bundle key
does not open ELI v3.

`eli.bundles.entitled` decides whether ELI v3 will start a bundle:

| Bundle | What it needs |
|---|---|
| Official (its `edition` or id is in `OFFICIAL_BUNDLES`, `eli/licensing/products.py`) | An activated key for that product, or an ELI v3 key that includes it (a bundled sale), covering the bundle's major version. Releases before 1.0 count as 1.x |
| From another publisher | Nothing from us: its publisher licenses it |

A bundle key is activated like ELI v3's: `eli --activate-key 'ELIV3-…'`. Opening a bundle from the
Bundles menu without one offers to take the key there and then. Every copy checks them, as it
checks ELI v3's own key.

This decides only what ELI v3 starts. A bundle that also runs on its own (they all
do) has to check its own key there.
