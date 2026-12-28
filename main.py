import asyncio
import functools
import os
import sys
import traceback

# The decky plugin module is located at decky-loader/plugin
# For easy intellisense checkout the decky-loader code repo
# and add the `decky-loader/plugin/imports` path to `python.analysis.extraPaths` in `.vscode/settings.json`
import decky

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "py_modules"))

from decky_xess import cleanup, games, installer, inventory, report, runs, state, verify  # noqa: E402
from decky_xess.sysutil import state_lock  # noqa: E402

WRAPPER_SRC = games.WRAPPER_SRC
EXPECTED = (games.WriteRefused, installer.SetupError, ValueError)


def _log_failure(operation, appid, error):
    # Keep file, line and function, even for a raise with private text in the source line.
    frames = [frame.splitlines()[0] for frame in traceback.format_tb(error.__traceback__)]
    decky.logger.error("%s %s: failed (%s)\n%s", operation, appid, type(error).__name__, "\n".join(frames))


class Plugin:
    def _progress(self, op, stage, done=0, total=0):
        if not self.loop.is_closed():
            event = {"op": op, "stage": stage, "done": done, "total": total}
            asyncio.run_coroutine_threadsafe(decky.emit("progress", event), self.loop)

    async def _bg(self, fn, *args, operation=None):
        """Only the panel gets full results and errors: both can contain private launch options."""
        loop = asyncio.get_event_loop()
        # Per-game functions take (ctx, appid, ...). Never log an unvalidated string as an app ID.
        appid = args[1] if len(args) > 1 and type(args[1]) is int else "-"
        try:
            kw = {}
            if operation in ("setup_package", "setup_tools", "set_frame_generation", "repair_component"):
                kw["progress"] = functools.partial(self._progress, operation)
            result = await loop.run_in_executor(None, functools.partial(fn, *args, **kw))
            if kw:
                self._progress(operation, "")  # the frontend may still have Steam changes to make
        except EXPECTED as e:
            decky.logger.info("%s %s: refused (%s)", operation or fn.__name__, appid, type(e).__name__)
            return {"error": str(e)}
        except Exception as e:
            _log_failure(operation or fn.__name__, appid, e)
            return {"error": str(e)}
        finally:
            if operation:
                # A failed change can still leave files behind. Never publish a pre-write snapshot.
                self.ctx.invalidate()
        if operation:
            outcome = "ok"
            if result.get("ok") is False:
                outcome = "mismatch" if fn is games.confirm else "failed"
            elif fn is runs.run_result:
                outcome = result.get("status", "no game")
            elif result.get("changed") is False:
                outcome = "options unchanged"
            decky.logger.info("%s %s: %s", operation, appid, outcome)
        return result

    # --- read only ---

    async def list_games(self):
        return await self._bg(report.list_games, self.ctx)

    async def game_report(self, appid: int, launch_options: str = None, running: bool = False, compat_tool: str = None,
                          choice: dict = None):
        # None: Steam did not answer (the driver check says so), not empty options
        return await self._bg(report.game_report, self.ctx, appid, launch_options, bool(running),
                              compat_tool or None, choice)

    async def games_overview(self):
        return await self._bg(report.games_overview, self.ctx)

    async def game_card(self, appid: int, launch_options: str = None, compat_tool: str = None):
        return await self._bg(report.game_card, self.ctx, appid, launch_options, compat_tool or None)

    async def remember_compat_tool(self, appid: int, previous: str, current: str):
        return await self._bg(games.remember_compat, self.ctx, appid, previous or "", current or "",
                              operation="remember_compat_tool")

    async def uninstalled_games(self):
        return await self._bg(cleanup.uninstalled_games, self.ctx)

    async def leftover_size(self, appid: int):
        return await self._bg(cleanup.leftover_size, self.ctx, appid)

    async def forget_uninstalled(self, appid: int, remove_folder: bool = False, current_options: str = None,
                                 current_tool: str = None):
        if current_options is None or current_tool is None:
            return {"error": "Read the current launch options and compatibility tool from Steam first"}
        return await self._bg(cleanup.forget_uninstalled, self.ctx, appid, bool(remove_folder), current_options, current_tool,
                              operation="forget_uninstalled")

    async def forget_compat_tool(self, appid: int):
        return await self._bg(games.forget_compat, self.ctx, appid, operation="forget_compat_tool")

    async def get_plugin_settings(self):
        return await self._bg(state.load_plugin_settings, self.ctx.paths)

    # --- writes (each refused in read-only mode) ---

    async def set_read_only(self, on: bool):
        def save():
            with state_lock(self.ctx.paths):
                s = state.load_plugin_settings(self.ctx.paths)
                s["read_only"] = bool(on)
                state.save_plugin_settings(self.ctx.paths, s)
                return s
        return await self._bg(save, operation="set_read_only")

    async def set_overlay(self, appid: int, launch_options: str, on: bool):
        return await self._bg(games.set_overlay, self.ctx, appid, launch_options or "", bool(on), WRAPPER_SRC,
                              operation="set_overlay")

    async def set_frame_generation(self, appid: int, launch_options: str, fg: int):
        return await self._bg(games.set_frame_generation, self.ctx, appid, launch_options or "", int(fg or 0),
                              WRAPPER_SRC, operation="set_frame_generation")

    async def setup_package(self):
        return await self._bg(games.setup_package, self.ctx, WRAPPER_SRC, operation="setup_package")

    async def remove_package(self):
        return await self._bg(games.remove_package, self.ctx, operation="remove_package")

    async def dependents(self, what: str):
        return await self._bg(games.dependents, self.ctx, what)

    async def remove_everything_plan(self, current: dict = None, only_appid: int = None):
        # only_appid: Remove changes for this game (no global, package or tool steps)
        return await self._bg(cleanup.remove_everything_plan, self.ctx, current, only_appid)

    async def remove_everything_finish(self, confirmed: dict, only_appid: int = None):
        return await self._bg(cleanup.remove_everything_finish, self.ctx, confirmed, None, only_appid,
                              operation="remove_everything_finish")

    async def installed_overview(self, appid: int = None, launch_options: str = None, compat_tool: str = None):
        return await self._bg(inventory.overview, self.ctx, appid, launch_options, compat_tool)

    async def repair_component(self, component: str):
        return await self._bg(inventory.repair_component, self.ctx, component, WRAPPER_SRC,
                              operation="repair_component")

    async def remove_component(self, unit: str):
        return await self._bg(inventory.remove_component, self.ctx, unit, operation="remove_component")

    async def repair_proton(self, appid: int, launch_options: str, compat_tool: str, running: bool = False):
        return await self._bg(inventory.repair_proton, self.ctx, appid, launch_options, compat_tool, bool(running),
                              operation="repair_proton")

    async def enable_game(self, appid: int, launch_options: str, settings: dict, running: bool = False,
                          compat_tool: str = None):
        return await self._bg(games.enable, self.ctx, appid, launch_options or "", settings or {}, WRAPPER_SRC,
                              bool(running), compat_tool, operation="enable_game")

    async def disable_game(self, appid: int, launch_options: str, running: bool = False):
        return await self._bg(games.disable, self.ctx, appid, launch_options or "", bool(running),
                              operation="disable_game")

    async def confirm_options(self, appid: int, read_back: str):
        return await self._bg(games.confirm, self.ctx, appid, read_back, operation="confirm_options")

    async def retry_pending(self, appid: int, current_options: str):
        return await self._bg(games.retry_pending, self.ctx, appid, current_options, operation="retry_pending")

    async def update_game_settings(self, appid: int, settings: dict, launch_options: str):
        return await self._bg(games.update_settings, self.ctx, appid, settings or {}, launch_options or "",
                              operation="update_game_settings")

    async def setup_tools(self):
        return await self._bg(games.setup_tools, self.ctx, operation="setup_tools")

    async def check_inject(self, appid: int, launch_options: str, opts: dict):
        return await self._bg(games.check_inject, self.ctx, appid, launch_options, opts)

    async def reconfigure_inject(self, appid: int, opts: dict):
        return await self._bg(games.reconfigure_inject, self.ctx, appid, opts, operation="reconfigure_inject")

    async def enable_inject(self, appid: int, launch_options: str, opts: dict, running: bool = False):
        return await self._bg(games.enable_inject, self.ctx, appid, launch_options or "", opts or {}, WRAPPER_SRC,
                              bool(running), operation="enable_inject")

    async def disable_inject(self, appid: int, launch_options: str, running: bool = False, current_tool: str = None):
        return await self._bg(games.disable_inject, self.ctx, appid, launch_options or "", bool(running), current_tool,
                              operation="disable_inject")

    async def global_status(self):
        return await self._bg(games.global_status, self.ctx)

    async def global_enable(self, choice: dict):
        return await self._bg(games.global_enable, self.ctx, choice or {}, operation="global_enable")

    async def driver_choices(self, appid: int = None, launch_options: str = None):
        return await self._bg(games.driver_choices, self.ctx, appid, launch_options)

    async def set_game_driver(self, appid: int, choice: str, launch_options: str, replace_manual: bool = False,
                              running: bool = False):
        return await self._bg(games.set_game_driver, self.ctx, appid, choice, launch_options, bool(replace_manual),
                              bool(running), operation="set_game_driver")

    async def set_default_driver(self, choice: str):
        return await self._bg(games.set_default_driver, self.ctx, choice, operation="set_default_driver")

    async def global_disable(self):
        return await self._bg(games.global_disable, self.ctx, operation="global_disable")

    async def restart_game_mode(self):
        return await self._bg(games.restart_game_mode, self.ctx, operation="restart_game_mode")

    # --- before and after a run (the frontend calls these on Steam's app lifetime notifications) ---

    async def set_last_played(self, appid: int):
        # Like a run result: skipped quietly in read-only mode (the panel keeps it for this session).
        def last_played():
            if type(appid) is not int or not 0 < appid <= 0xffffffff:
                raise ValueError("Invalid Steam app ID")
            with state_lock(self.ctx.paths):
                settings = state.load_plugin_settings(self.ctx.paths)
                if not settings["read_only"] and settings.get("last_played") != appid:
                    settings["last_played"] = appid
                    state.save_plugin_settings(self.ctx.paths, settings)
            return {}
        return await self._bg(last_played)

    async def launch_check(self, appid: int, launch_options: str = None, since: float = None):
        return await self._bg(runs.launch_check, self.ctx, appid, launch_options,
                              float(since) if since else None)

    async def run_result(self, appid: int, since: float, end: float = None):
        return await self._bg(runs.run_result, self.ctx, appid, float(since or 0), float(end) if end else None,
                              operation="run_result")

    # --- Decky's hooks ---

    async def _main(self):
        self.loop = asyncio.get_running_loop()
        self.ctx = report.Context(decky.DECKY_USER_HOME, journal=verify.journal_lines, watch=True)
        try:
            summary = await self.loop.run_in_executor(None, games.refresh_runtime, self.ctx)
            decky.logger.info("refresh_runtime: %s", summary)
        except Exception as e:
            _log_failure("refresh_runtime", "-", e)
        decky.logger.info("decky-xess loaded")

    async def _unload(self):
        decky.logger.info("decky-xess unloaded")

    async def _uninstall(self):
        # the package, the wrapper and the files in Steam's folders stay until the panel removes them
        decky.logger.info("decky-xess uninstalled; its folder is left as it is")
