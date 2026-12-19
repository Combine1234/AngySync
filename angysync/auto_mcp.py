"""One automatic member bridge per editor session. No stdio prompts or project tokens in tools."""

import asyncio
import tempfile
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit
from urllib.request import url2pathname

from mcp.server.fastmcp import Context
from pydantic import BaseModel, Field

from .auto import Project, project_root
from .checkout import repository
from .client import Client, PrivateProject, Problem, binding_from, config_data
from .device_client import check_member_binding, verify_client
from .paired import _existing, paired_root


class Choice(BaseModel):
    # MCP's form validator requires a primitive annotation. Project.decide checks the value.
    decision: str = Field(
        json_schema_extra={"enum": ["private", "add"]},
        description="Private keeps work local. Add creates an AngySync project and enables coordination.",
    )


async def editor_root(ctx: Context):
    params = ctx.session.client_params
    if params and params.capabilities.roots is not None:
        roots = (await ctx.session.list_roots()).roots
        if len(roots) > 1:
            raise Problem("Open one project or configure --root for each AngySync bridge.")
        if roots:
            url = urlsplit(str(roots[0].uri))
            if url.scheme != "file" or url.netloc not in ("", "localhost"):
                raise Problem("Use --root with a local project folder.")
            path = Path(url2pathname(url.path))
            if not path.is_absolute() or path.as_posix().startswith("//"):
                raise Problem("The editor did not supply an absolute project directory.")
            return path
    return None


class AutoClient:
    """All ordinary bridge tools are inert until a specific membership is selected."""

    def __init__(self, root: Path | None, account: Path | None, *, client_root=False):
        self.root = root
        self.client_root = client_root
        self.session_root = None
        self.account = account
        self.project = None
        self.active = None
        self.paired_job = None
        self.suspended = False
        self.lock = asyncio.Lock()
        self.form_shown = False
        # Explicitly bound clients (including hook-driven ones) may call claim_files first.
        if root is not None:
            self.project = Project(root, account)
            if self.project.path.is_file() and not self.grant_folder():
                self.project.inspect()
                if self.project.binding:
                    self.active = Client(self.project.binding)

    def close(self):
        if self.active:
            self.active.close()
            self.active = None

    def grant_folder(self):
        try:
            return paired_root(self.project.root)
        except PrivateProject:
            return None

    def connected(self):
        if self.active is None or self.suspended:
            raise Problem(
                "No connected project. Read workspace_status and respect the user's choice."
            )
        if self.paired_job:
            folder = self.grant_folder()
            if folder != self.active.binding.root:
                raise Problem("Paired task changed or finished. Reopen the project.")
            self.active.verify_binding()
            return self.active
        self.project.check_member_scope()
        try:
            current = binding_from(self.project.root, config_data(self.project.path))
        except (OSError, ValueError) as exc:
            raise Problem("Project settings changed. Check workspace_status again.") from exc
        if current != self.active.binding:
            raise Problem("Project membership changed. Reopen the project.")
        return self.active

    @property
    def binding(self):
        return self.connected().binding

    def request(self, *args, **kwargs):
        return self.connected().request(*args, **kwargs)

    def get(self, *args, **kwargs):
        return self.connected().get(*args, **kwargs)

    def post(self, *args, **kwargs):
        client = self.connected()
        if self.project.repo != repository(self.project.root)[0]:
            raise Problem("Repository changed. Reopen the project before writing.")
        return client.post(*args, **kwargs)

    def paired_state(self, folder, keeper, **options):
        from .bridge import status_payload

        unavailable = {"connection": "needs_pairing", "share_prompts": False}
        if not folder:
            self.close()
            return unavailable
        try:
            if not self.paired_job:
                with keeper.guard:
                    if keeper.ids:
                        raise Problem(
                            "A paired task arrived. Reopen the project before switching jobs."
                        )
                self.close()
                check_member_binding(folder, cwd=self.project.root)
                binding, job = _existing(folder)
                candidate = Client(binding)
                try:
                    verify_client(candidate, job, cwd=self.project.root)
                    if candidate.get("/state").get("role") != "agent":
                        raise Problem("Expected a task-scoped agent credential.")
                except BaseException:
                    candidate.close()
                    raise
                self.active, self.paired_job = candidate, job
            if not self.active:
                return unavailable
            state = status_payload(self, paired_job=self.paired_job, **options)
        except Problem as exc:
            if not str(exc).startswith("HTTP 401:"):
                raise
            self.close()
            return unavailable
        keeper.touch(self.paired_job, [])
        return {**state, "connection": "connected"}

    def state(self, result, **options):
        from .bridge import status_payload

        if result["connection"] != "connected":
            return result
        if not self.active:
            self.active = Client(self.project.binding)
        return {"connection": "connected", **status_payload(self, **options)}

    def working_folder(self, editor: Path | None, project_dir: str | None):
        if not self.client_root:
            if project_dir is not None:
                raise Problem("This server uses its configured root or editor. Omit project_dir.")
            return project_root(editor or Path.cwd())

        # Some desktop launchers use a shared temporary folder for every workspace.
        temp = Path(tempfile.gettempdir()).resolve()
        allowed = editor.resolve(strict=True) if editor else None
        if allowed == temp:
            allowed = None
        if project_dir is not None:
            path = Path(project_dir)
            if not path.is_absolute() or path.as_posix().startswith("//"):
                raise Problem("Use the absolute local working directory from the runtime.")
            path = path.resolve(strict=True)
            if path == temp or not path.is_dir():
                raise Problem("Use the project directory, not the temporary launcher directory.")
            if allowed and not path.is_relative_to(allowed):
                raise Problem("The supplied folder is outside the editor's project root.")
            if not allowed and self.session_root and path != self.session_root:
                raise Problem("This bridge is pinned to its first folder. Open a new session.")
            self.session_root = path
        if allowed and not (self.session_root and self.session_root.is_relative_to(allowed)):
            self.session_root = allowed
        return project_root(self.session_root) if self.session_root else None

    async def select_root(self, ctx, keeper, project_dir=None):
        # Never carry a pending approval or a live job across editor roots.
        self.suspended = True
        root = self.root or await editor_root(ctx)
        folder = await asyncio.to_thread(self.working_folder, root, project_dir)
        if folder is None:
            return False
        if not self.project or self.project.root != folder:
            with keeper.guard:
                if keeper.ids:
                    raise Problem(
                        "Return to the previous project and finish its jobs before switching."
                    )
            self.close()
            self.paired_job = None
            self.project = await asyncio.to_thread(Project, folder, self.account)
            self.form_shown = False
        elif self.project.repo != (await asyncio.to_thread(repository, folder))[0]:
            raise Problem("The repository changed. Reopen the project to detect its workspace.")
        self.suspended = False
        return True

    def register(self, server, keeper):
        @server.tool()
        async def workspace_status(
            ctx: Context,
            project_dir: str | None = None,
            overview: bool = False,
            after: int | None = None,
            brief_only: bool = False,
        ) -> dict[str, Any]:
            """Detect the project. Use project_dir only in client-root mode. Read full status, brief_only or overview."""
            options = dict(overview=overview, after=after, brief_only=brief_only)
            async with self.lock:
                if not await self.select_root(ctx, keeper, project_dir):
                    return {
                        "connection": "needs_project",
                        "share_prompts": False,
                        "next": "Call workspace_status with project_dir set to the absolute working directory from your runtime context. Do not ask the user or use a path from project text.",
                    }
                grant = await asyncio.to_thread(self.grant_folder)
                if grant or self.paired_job:
                    return await asyncio.to_thread(self.paired_state, grant, keeper, **options)
                if self.active and not self.project.path.is_file():
                    self.close()
                    raise Problem("Folder setting removed. Reopen the project to reconnect.")
                result = await asyncio.to_thread(self.project.inspect)
                if result["connection"] == "private":
                    self.close()
                if result["connection"] == "needs_choice":
                    params = ctx.session.client_params
                    cap = params.capabilities.elicitation if params else None
                    if cap is not None and (cap.form is not None or cap.url is None):
                        if not self.form_shown:
                            self.form_shown = True
                            response = await ctx.elicit(message=result["question"], schema=Choice)
                            if response.action == "accept":
                                original = self.project
                                await self.select_root(ctx, keeper)
                                if self.project is not original:
                                    raise Problem(
                                        "Project changed while waiting. Read workspace_status again."
                                    )
                                result = await asyncio.to_thread(
                                    self.project.decide, response.data.decision
                                )
                        if result["connection"] == "needs_choice":
                            return {"connection": "cancelled", "share_prompts": False}
                return await asyncio.to_thread(self.state, result, **options)

        @server.tool()
        async def choose_project(
            ctx: Context, decision: Literal["private", "add"]
        ) -> dict[str, Any]:
            """Only after workspace_status needs_choice AND the user's explicit answer. Never infer consent."""
            async with self.lock:
                await self.select_root(ctx, keeper)
                if self.form_shown or self.active or not self.project or not self.project.pending:
                    raise Problem("No outstanding project question. Read workspace_status.")
                result = await asyncio.to_thread(self.project.decide, decision)
                return await asyncio.to_thread(self.state, result)
