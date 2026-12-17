"""Windows guided launcher for the local Docker Compose workspace."""
from __future__ import annotations

import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk


ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT / ".env"


def read_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if not line or line.lstrip().startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def write_env(values: dict[str, str]) -> None:
    if not values.get("POSTGRES_PASSWORD") or values["POSTGRES_PASSWORD"].startswith("replace-with-"):
        values["POSTGRES_PASSWORD"] = secrets.token_urlsafe(32)
    if not values.get("PTA_SECRET") or values["PTA_SECRET"].startswith("replace-with-"):
        values["PTA_SECRET"] = secrets.token_urlsafe(48)
    values.setdefault("PTA_PORT", "8000")
    values.setdefault("PTA_MAX_UPLOAD_MB", "20")
    values.setdefault("OPENAI_API_KEY", "")
    values.setdefault("GEMINI_API_KEY", "")
    values.setdefault("PTA_COOKIE_SECURE", "false")
    values.setdefault("PTA_ALLOWED_HOSTS", "localhost,127.0.0.1")
    order = ("POSTGRES_PASSWORD", "PTA_SECRET", "PTA_PORT", "PTA_MAX_UPLOAD_MB",
             "OPENAI_API_KEY", "GEMINI_API_KEY", "PTA_COOKIE_SECURE", "PTA_ALLOWED_HOSTS")
    content = "".join(f"{key}={values.get(key, '')}\n" for key in order)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=ROOT, prefix=".env.",
                                     delete=False) as temporary:
        temporary.write(content)
        temporary_path = Path(temporary.name)
    if os.name == "nt":
        identity = subprocess.run(["whoami", "/user"], capture_output=True, text=True, check=True)
        sid = next((part for part in identity.stdout.split() if part.startswith("S-1-")), None)
        if sid:
            subprocess.run(["icacls", str(temporary_path), "/inheritance:r", "/grant:r", f"*{sid}:(R,W)"],
                           capture_output=True, check=True)
    os.replace(temporary_path, ENV_FILE)


class Launcher(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Political Text Annotator")
        self.geometry("560x520")
        self.minsize(520, 480)
        self.values = read_env()
        self.username = tk.StringVar(value="owner")
        self.password = tk.StringVar()
        self.confirm = tk.StringVar()
        self.openai = tk.StringVar(value=self.values.get("OPENAI_API_KEY", ""))
        self.gemini = tk.StringVar(value=self.values.get("GEMINI_API_KEY", ""))
        self.port = tk.StringVar(value=self.values.get("PTA_PORT", "8000"))
        self.account_mode = tk.StringVar(value="existing" if ENV_FILE.exists() else "create")
        self.status = tk.StringVar(value="Docker Desktop is required. Your texts stay in local Docker volumes.")
        self._build()

    def _build(self) -> None:
        body = ttk.Frame(self, padding=24)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Start your research workspace", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        ttk.Label(body, text="Set up once. The workspace opens in your browser when it is ready.",
                  wraplength=480).pack(anchor="w", pady=(4, 18))
        account_choices = ttk.Frame(body)
        account_choices.pack(fill="x", pady=(0, 6))
        ttk.Radiobutton(account_choices, text="I already have an administrator account",
                        variable=self.account_mode, value="existing",
                        command=self._account_mode_changed).pack(anchor="w")
        ttk.Radiobutton(account_choices, text="Create another administrator account",
                        variable=self.account_mode, value="create",
                        command=self._account_mode_changed).pack(anchor="w")
        self.account_frame = ttk.Frame(body)
        self._field(self.account_frame, "Administrator username", self.username, 0)
        self._field(self.account_frame, "Administrator password (12+ characters)", self.password, 1, "*")
        self._field(self.account_frame, "Confirm password", self.confirm, 2, "*")
        self.account_message = tk.StringVar(value="Use your existing login. Choose the other option only to add an administrator.")
        self.account_message_label = ttk.Label(body, textvariable=self.account_message, wraplength=490)
        self.account_message_label.pack(anchor="w", pady=(0, 8))
        ttk.Separator(body).pack(fill="x", pady=15)
        self.provider_status = tk.StringVar()
        ttk.Label(body, textvariable=self.provider_status, wraplength=490).pack(anchor="w")
        self._field(body, "OpenAI API key", self.openai, 3, "*")
        self._field(body, "Gemini API key", self.gemini, 4, "*")
        self._field(body, "Local port", self.port, 5)
        self.openai.trace_add("write", lambda *_: self._update_provider_status())
        self.gemini.trace_add("write", lambda *_: self._update_provider_status())
        self._update_provider_status()
        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=16)
        actions = (
            ("Set up and open", self.setup), ("Start and open", self.start_existing),
            ("Open workspace", self.open_app), ("Load sample projects", self.load_demo),
            ("Save settings", self.save_settings), ("Stop workspace", self.stop),
        )
        for index, (label, action) in enumerate(actions):
            ttk.Button(buttons, text=label, command=action).grid(
                row=index // 3, column=index % 3, sticky="ew", padx=3, pady=3)
        for column in range(3):
            buttons.columnconfigure(column, weight=1)
        self.status_label = ttk.Label(body, textvariable=self.status, wraplength=490)
        self.status_label.pack(anchor="w", pady=(8, 0))
        self._account_mode_changed()

    @staticmethod
    def _field(parent: ttk.Widget, label: str, value: tk.StringVar, row: int,
               mask: str | None = None) -> None:
        frame = ttk.Frame(parent)
        frame.pack(fill="x", pady=4)
        ttk.Label(frame, text=label, width=42).pack(side="left")
        entry = ttk.Entry(frame, textvariable=value, show=mask)
        entry.pack(side="left", fill="x", expand=True)

    def _background(self, label: str, operation, open_on_success: bool = False) -> None:
        self.status.set(label)
        def run() -> None:
            try:
                result = operation()
                should_open = open_on_success and not isinstance(result, str)
                message = result if isinstance(result, str) else (
                    "Workspace is ready. Opening it in your browser…" if should_open else "Done.")
                self.after(0, self.status.set, message)
                if should_open:
                    self.after(0, self.open_app)
            except Exception:
                message = "Setup did not finish. Check Docker Desktop, then try again. Project data was preserved."
                self.after(0, self.status.set, message)
        threading.Thread(target=run, daemon=True).start()

    def _compose(self, *args: str, input_text: str | None = None) -> str:
        result = subprocess.run(["docker", "compose", *args], cwd=ROOT, input=input_text,
                                capture_output=True, text=True, timeout=900)
        if result.returncode:
            raise RuntimeError("Compose operation failed")
        return result.stdout

    def _ensure_docker(self) -> None:
        subprocess.run(["docker", "info"], capture_output=True, check=True, timeout=30)

    def _settings(self) -> dict[str, str]:
        values = read_env()
        port = self.port.get().strip()
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError("Enter a valid local port")
        selected = int(port)
        try:
            with socket.create_connection(("127.0.0.1", selected), timeout=0.3):
                healthy = urllib.request.urlopen(f"http://127.0.0.1:{selected}/health", timeout=1).status == 200
        except OSError:
            healthy = False
        if not healthy:
            with socket.socket() as probe:
                try:
                    probe.bind(("127.0.0.1", selected))
                except OSError:
                    with socket.socket() as free_port:
                        free_port.bind(("127.0.0.1", 0))
                        selected = free_port.getsockname()[1]
                    self.port.set(str(selected))
                    messagebox.showinfo("Port in use", f"Port {port} is occupied. The workspace will use {selected}.")
        values["PTA_PORT"] = str(selected)
        values["OPENAI_API_KEY"] = self.openai.get().strip()
        values["GEMINI_API_KEY"] = self.gemini.get().strip()
        return values

    def _admin_exists(self) -> bool:
        output = self._compose("exec", "-T", "db", "psql", "-U", "pta", "-d", "pta", "-tAc",
                               "SELECT EXISTS (SELECT 1 FROM users WHERE admin = true AND active = true)")
        return output.strip() == "t"

    def _account_mode_changed(self) -> None:
        if self.account_mode.get() == "create":
            self.account_frame.pack(fill="x")
            self.account_message.set("Enter the new administrator username and password. Your current accounts stay in place.")
        else:
            self.account_frame.pack_forget()
            self.password.set("")
            self.confirm.set("")
            self.account_message.set("Use your existing login. Choose the other option only to add an administrator.")

    def _update_provider_status(self) -> None:
        configured = []
        if self.openai.get().strip():
            configured.append("OpenAI")
        if self.gemini.get().strip():
            configured.append("Gemini")
        if configured:
            self.provider_status.set(f"AI provider ready: {', '.join(configured)}. Keys are hidden and saved locally.")
        else:
            self.provider_status.set("No AI provider key configured. Human annotation works now. Add an OpenAI or Gemini key to run AI annotation.")

    def setup(self) -> None:
        username = self.username.get().strip()
        password = self.password.get()
        if not username or len(password) < 12 or password != self.confirm.get():
            messagebox.showerror("Check account details", "Enter a username and matching password of at least 12 characters.")
            return
        try:
            write_env(self._settings())
        except Exception:
            messagebox.showerror("Could not save settings", "Check that this folder is writable.")
            return
        def operation() -> None:
            self._ensure_docker()
            self._compose("up", "-d", "--build", "db")
            self._compose("--profile", "setup", "run", "--rm", "init")
            if not self._admin_exists():
                self._compose("run", "--rm", "-T", "web", "pta", "create-user", username,
                              "--admin", "--password-stdin", input_text=f"{password}\n{password}\n")
            self.after(0, self.account_mode.set, "existing")
            self.after(0, self._account_mode_changed)
            self._compose("up", "-d", "web", "worker")
            self._wait_health()
        self._background("Setting up PostgreSQL, account, and workspace…", operation, open_on_success=True)

    def start_existing(self) -> None:
        if not ENV_FILE.exists():
            self.account_mode.set("create")
            self._account_mode_changed()
            messagebox.showinfo("First launch", "Choose Set up and open to create your first administrator account.")
            return
        create_admin = self.account_mode.get() == "create"
        username = self.username.get().strip()
        password = self.password.get()
        if create_admin and (not username or len(password) < 12 or password != self.confirm.get()):
            messagebox.showerror("Check account details", "Enter a username and matching password of at least 12 characters.")
            return
        try:
            write_env(self._settings())
        except Exception:
            messagebox.showerror("Could not save settings", "Check the port and folder permissions.")
            return
        def operation() -> None:
            self._ensure_docker()
            self._compose("up", "-d", "web", "worker")
            account_exists = self._admin_exists()
            if not account_exists and not create_admin:
                self.after(0, self.account_mode.set, "create")
                self.after(0, self._account_mode_changed)
                return "No administrator found. Create the first account above, then select Start and open."
            if create_admin:
                self._compose("run", "--rm", "-T", "web", "pta", "create-user", username,
                              "--admin", "--password-stdin", input_text=f"{password}\n{password}\n")
            self._wait_health()
            if create_admin:
                self.after(0, self.account_mode.set, "existing")
                self.after(0, self._account_mode_changed)
        self._background("Starting your existing workspace…", operation, open_on_success=True)

    def save_settings(self) -> None:
        try:
            write_env(self._settings())
            self.status.set("Settings saved. Restart the workspace to apply provider keys.")
        except Exception:
            messagebox.showerror("Could not save settings", "Check the port and folder permissions.")

    def load_demo(self) -> None:
        def operation() -> None:
            self._compose("run", "--rm", "web", "pta", "demo", "--owner", self.username.get().strip())
        self._background("Loading synthetic sample projects…", operation)

    def stop(self) -> None:
        self._background("Stopping services and preserving your projects…",
                         lambda: self._compose("stop"))

    def _wait_health(self) -> None:
        url = f"http://127.0.0.1:{self.port.get().strip()}/health"
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(url, timeout=2) as response:
                    if response.status == 200:
                        return
            except (OSError, urllib.error.URLError):
                time.sleep(2)
        raise RuntimeError("Web service health check timed out")

    def open_app(self) -> None:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{self.port.get().strip()}")


if __name__ == "__main__":
    Launcher().mainloop()
