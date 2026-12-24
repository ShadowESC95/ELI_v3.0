from eli.core.paths import get_paths, project_root, data_dir, config_dir

def test_project_root():
    root = project_root()
    assert (root / "eli").exists()
    assert (root / "README.md").exists()

def test_data_dir(monkeypatch):
    """With nothing overriding it, a checkout keeps its state in its own artifacts/ folder."""
    monkeypatch.delenv("ELI_DATA_DIR", raising=False)
    monkeypatch.delenv("ELI_ARTIFACTS_DIR", raising=False)
    art = data_dir()
    assert art.parent == project_root()
    assert art.name == "artifacts"


def test_the_data_folder_follows_its_variable_as_it_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path / "one"))
    assert data_dir() == tmp_path / "one"
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path / "two"))
    assert data_dir() == tmp_path / "two"


def test_the_older_variable_name_counts_only_where_the_data_folder_is_not_set(tmp_path, monkeypatch):
    monkeypatch.delenv("ELI_DATA_DIR", raising=False)
    monkeypatch.setenv("ELI_ARTIFACTS_DIR", str(tmp_path / "old"))
    assert data_dir() == tmp_path / "old"
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path / "new"))
    assert data_dir() == tmp_path / "new"


def test_a_relative_data_folder_is_taken_from_the_install_not_the_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ELI_DATA_DIR", "somewhere")
    assert data_dir() == (project_root() / "somewhere").resolve()

def test_config_dir():
    cfg = config_dir()
    assert cfg.exists() or cfg.parent.exists()

def test_get_paths():
    paths = get_paths()
    assert paths.project_root == project_root()
    assert paths.artifacts_dir == data_dir()
    assert paths.user_db.suffix == ".sqlite3"
