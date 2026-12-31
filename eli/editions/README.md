# Edition packs

An edition pack is a folder here with a `manifest.json`: the name, a one-line summary, the persona,
kinds of capability and report templates meant for one field of work, and, for a product of its own,
an `app` block that says how ELI finds and starts that product.

`discover_editions()` reads every manifest. One thing in ELI uses them: `eli.bundles.bundle_apps`
takes the `app` blocks of the products that work with ELI v3 (ELI Legal, ELI VR, ELI CAx, ELI
Creation Station), so that Extensions can list, start and stop them (`docs/BUNDLES.md`).

Everything else in a manifest is a plan. Every pack says `"status": "scaffold"`: its persona,
capability and template names are not connected to anything, and its `personas/` and `templates/`
folders are empty. ELI v3 is one product, sold whole, and choosing an edition is not possible in it.

A licence names a product (`eli/licensing/products.py`), never an edition.
