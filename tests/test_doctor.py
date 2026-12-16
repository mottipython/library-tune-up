import subprocess

from tuneup import setup


def which_from(found):
    return lambda cmd: f"/usr/bin/{cmd}" if cmd in found else None


def test_package_manager_detection():
    assert setup.package_manager(which_from({"dnf"}), lambda: "Linux") == "dnf"
    assert setup.package_manager(which_from({"apt-get"}), lambda: "Linux") == "apt"
    assert setup.package_manager(which_from({"brew", "dnf"}), lambda: "Darwin") == "brew"
    assert setup.package_manager(which_from({"winget"}), lambda: "Windows") == "winget"
    assert setup.package_manager(which_from({"brew"}), lambda: "Linux") is None
    assert setup.package_manager(which_from(set()), lambda: "Linux") is None


def test_install_commands_show_sudo_and_right_package():
    assert setup.install_command("fpcalc", "apt") == ["sudo", "apt-get", "install", "-y", "libchromaprint-tools"]
    assert setup.install_command("fpcalc", "dnf") == ["sudo", "dnf", "install", "-y", "chromaprint-tools"]
    assert setup.install_command("rclone", "brew") == ["brew", "install", "rclone"]
    assert setup.install_command("fpcalc", "winget") is None
    assert setup.install_command("docker", "dnf") is None


def test_check_tools_marks_missing():
    res = {t["tool"]: t for t in setup.check_tools(which_from({"ffmpeg", "ffprobe"}))}
    assert res["ffmpeg"]["path"] and res["ffmpeg"]["required"]
    assert res["fpcalc"]["path"] is None and not res["fpcalc"]["required"]


def test_find_navidrome_from_docker_ps():
    out = subprocess.CompletedProcess([], 0, stdout="slskd slskd/slskd\nmusic deluan/navidrome:latest\n")
    assert setup.find_navidrome(lambda *a, **k: out, which_from({"docker"})) == "music"
    assert setup.find_navidrome(lambda *a, **k: out, which_from(set())) == ""


def test_doctor_never_runs_without_a_yes(tmp_path, monkeypatch):
    cfg = tmp_path / "tuneup.toml"
    cfg.write_text(f'music_dir = "{tmp_path.as_posix()}"\n')
    ran = []
    fake_run = lambda cmd, *a, **k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0, stdout="")
    bad = setup.doctor(cfg, interactive=True, inp=lambda q: "n", run=fake_run, which=which_from({"dnf"}))
    assert bad >= 2  # ffmpeg and ffprobe missing
    assert not any(c[:1] == ["sudo"] for c in ran)
    setup.doctor(cfg, interactive=True, inp=lambda q: "y", run=fake_run, which=which_from({"dnf"}))
    assert ["sudo", "dnf", "install", "-y", "ffmpeg"] in ran


def test_doctor_without_config_reports_it(tmp_path):
    bad = setup.doctor(tmp_path / "missing.toml", interactive=False, which=which_from({"ffmpeg", "ffprobe"}))
    assert bad == 1


def test_setup_writes_config(tmp_path):
    answers = iter([str(tmp_path / "Music"), str(tmp_path / "work"), str(tmp_path / "staging"), "me@example.org", "256",
                    "", "", "", "n", "n"])
    path = tmp_path / "tuneup.toml"
    fake_run = lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 0, stdout="")
    setup.setup(path, inp=lambda q: next(answers, ""), run=fake_run, which=which_from(set()))
    from tuneup.config import load
    cfg = load(path)
    assert cfg.musicbrainz_contact == "me@example.org" and cfg.quality_floor_kbps == 256
