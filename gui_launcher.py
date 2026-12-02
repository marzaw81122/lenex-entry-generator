import json
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

BASE_DIR = Path(__file__).resolve().parent
LENEX_SCRIPT = BASE_DIR / "lenex_gen.py"
STATE_FILE = BASE_DIR / ".last_paths.json"


def load_last_paths() -> dict:
    if not STATE_FILE.is_file():
        return {}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def save_last_paths(paths: dict) -> None:
    try:
        STATE_FILE.write_text(
            json.dumps(paths, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass


def pick_file(
    title: str,
    filetypes: list[tuple[str, str]],
    last_file: str | None,
    fallback_dir: Path,
) -> Path | None:
    initial_dir = fallback_dir
    initial_file = ""
    if last_file:
        prev = Path(last_file)
        if prev.parent.exists():
            initial_dir = prev.parent
        if prev.exists():
            initial_file = prev.name

    selected = filedialog.askopenfilename(
        title=title,
        initialdir=str(initial_dir if initial_dir.exists() else BASE_DIR),
        initialfile=initial_file,
        filetypes=filetypes,
    )
    return Path(selected) if selected else None


def pick_save_file(last_output: str | None, fallback_dir: Path) -> Path | None:
    initial_dir = fallback_dir
    initial_name = "zgloszenie_gotowe.lxf"
    if last_output:
        prev = Path(last_output)
        if prev.parent.exists():
            initial_dir = prev.parent
        if prev.name:
            initial_name = prev.name

    selected = filedialog.asksaveasfilename(
        title="Zapisz wygenerowany plik zgłoszeniowy",
        initialdir=str(initial_dir if initial_dir.exists() else BASE_DIR),
        initialfile=initial_name,
        defaultextension=".lxf",
        filetypes=[("Plik LENEX (.lxf)", "*.lxf"), ("Wszystkie pliki", "*.*")],
    )
    return Path(selected) if selected else None


def main() -> None:
    if not LENEX_SCRIPT.is_file():
        print("Błąd: Nie znaleziono pliku lenex_gen.py.", file=sys.stderr)
        sys.exit(1)

    last_paths = load_last_paths()

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)

    config_path = pick_file(
        "1/3 — Wybierz plik konfiguracji klubu (.json)",
        [("Pliki JSON", "*.json"), ("Wszystkie pliki", "*.*")],
        last_paths.get("config"),
        BASE_DIR / "configs",
    )
    if not config_path:
        print("Anulowano wybór pliku konfiguracji.")
        return

    invite_path = pick_file(
        "2/3 — Wybierz plik zaproszenia (.lxf lub .lef)",
        [("Pliki LENEX", "*.lxf *.lef"), ("Wszystkie pliki", "*.*")],
        last_paths.get("invite"),
        BASE_DIR,
    )
    if not invite_path:
        print("Anulowano wybór pliku zaproszenia.")
        return

    csv_path = pick_file(
        "3/3 — Wybierz plik zgłoszeń (.csv)",
        [("Pliki CSV", "*.csv"), ("Wszystkie pliki", "*.*")],
        last_paths.get("csv"),
        BASE_DIR / "examples",
    )
    if not csv_path:
        print("Anulowano wybór pliku CSV.")
        return

    output_path = pick_save_file(last_paths.get("output"), invite_path.parent)
    if not output_path:
        print("Anulowano wybór pliku wyjściowego.")
        return

    save_last_paths(
        {
            "config": str(config_path),
            "invite": str(invite_path),
            "csv": str(csv_path),
            "output": str(output_path),
        }
    )

    cmd = [
        sys.executable,
        str(LENEX_SCRIPT),
        "-c",
        str(config_path),
        "-i",
        str(invite_path),
        "-s",
        str(csv_path),
        "-o",
        str(output_path),
    ]

    print("Uruchamiam lenex_gen.py...\n" + "-" * 50)
    completed = subprocess.run(cmd, text=True, capture_output=True, check=False)
    if completed.stdout:
        print(completed.stdout.strip())
    if completed.stderr:
        print(completed.stderr.strip(), file=sys.stderr)
    print("-" * 50)

    if completed.returncode == 0:
        messagebox.showinfo(
            "Gotowe",
            f"Wygenerowano plik:\n{output_path}\n\nSzczegóły znajdziesz w oknie konsoli.",
        )
    else:
        summary = (
            completed.stderr or completed.stdout or "Wystąpił błąd podczas generowania."
        ).strip()
        messagebox.showerror("Błąd generowania", summary[-800:])


if __name__ == "__main__":
    main()