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

from decky_xess import games, installer, report, state, verify  # noqa: E402

WRAPPER_SRC = os.path.join(HERE, "bin", "decky-xess-run")
EXPECTED = (games.WriteRefused, installer.SetupError, ValueError)


class Plugin:
    async def _bg(self, fn, *args):
        """Runs blocking file work off Decky's event loop; errors come back as {"error": ...}."""
        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(None, functools.partial(fn, *args))
        except EXPECTED as e:
            decky.logger.info("%s refused: %s", getattr(fn, "__name__", fn), e)
            return {"error": str(e)}
        except Exception as e:  # the panel shows the message; the log has the details
            decky.logger.error("%s failed: %s\n%s", getattr(fn, "__name__", fn), e, traceback.format_exc())
            return {"error": str(e)}

    # --- read only ---

    async def list_games(self):
        return await self._bg(report.list_games, self.ctx)

    async def game_report(self, appid: int, launch_options: str, running: bool = False, compat_tool: str = None):
        return await self._bg(report.game_report, self.ctx, appid, launch_options or "", bool(running),
                              compat_tool or None)

    async def remember_compat_tool(self, appid: int, previous: str, current: str):
        res = await self._bg(games.remember_compat, self.ctx, appid, previous or "", current or "")
        decky.logger.info("remember_compat_tool %s: %s", appid, res)
        return res

    async def uninstalled_games(self):
        return await self._bg(games.uninstalled_games, self.ctx)

    async def forget_uninstalled(self, appid: int, remove_folder: bool = False):
        res = await self._bg(games.forget_uninstalled, self.ctx, appid, bool(remove_folder))
        decky.logger.info("forget_uninstalled %s: %s", appid, res)
        return res

    async def forget_compat_tool(self, appid: int):
        return await self._bg(games.forget_compat, self.ctx, appid)

    async def get_plugin_settings(self):
        return await self._bg(state.load_plugin_settings, self.ctx.paths)

    # --- writes (each refused in read-only mode) ---

    async def set_read_only(self, on: bool):
        def save():
            s = state.load_plugin_settings(self.ctx.paths)
            s["read_only"] = bool(on)
            state.save_plugin_settings(self.ctx.paths, s)
            decky.logger.info("read-only mode %s", "on" if on else "off")
            return s
        return await self._bg(save)

    async def set_overlay(self, appid: int, launch_options: str, on: bool):
        res = await self._bg(games.set_overlay, self.ctx, appid, launch_options or "", bool(on), WRAPPER_SRC)
        decky.logger.info("set_overlay %s %s: %s", appid, on, res)
        return res

    async def set_frame_generation(self, appid: int, launch_options: str, fg: int):
        res = await self._bg(games.set_frame_generation, self.ctx, appid, launch_options or "", int(fg or 0),
                             WRAPPER_SRC)
        decky.logger.info("set_frame_generation %s %s: %s", appid, fg, res)
        return res

    async def setup_package(self):
        res = await self._bg(games.setup_package, self.ctx, WRAPPER_SRC)
        decky.logger.info("setup_package: %s", res)
        return res

    async def remove_package(self):
        res = await self._bg(games.remove_package, self.ctx)
        decky.logger.info("remove_package: %s", res)
        return res

    async def enable_game(self, appid: int, launch_options: str, settings: dict, running: bool = False,
                          compat_tool: str = None):
        res = await self._bg(games.enable, self.ctx, appid, launch_options or "", settings or {}, WRAPPER_SRC,
                             bool(running), compat_tool)
        decky.logger.info("enable_game %s: %s", appid, res)
        return res

    async def disable_game(self, appid: int, launch_options: str, running: bool = False):
        res = await self._bg(games.disable, self.ctx, appid, launch_options or "", bool(running))
        decky.logger.info("disable_game %s: %s", appid, res)
        return res

    async def confirm_options(self, appid: int, read_back: str):
        res = await self._bg(games.confirm, self.ctx, appid, read_back or "")
        decky.logger.info("confirm_options %s: %s", appid, res)
        return res

    async def update_game_settings(self, appid: int, settings: dict, launch_options: str):
        return await self._bg(games.update_settings, self.ctx, appid, settings or {}, launch_options or "")

    async def setup_tools(self):
        res = await self._bg(games.setup_tools, self.ctx)
        decky.logger.info("setup_tools: %s", res)
        return res

    async def enable_inject(self, appid: int, launch_options: str, opts: dict, running: bool = False):
        res = await self._bg(games.enable_inject, self.ctx, appid, launch_options or "", opts or {}, WRAPPER_SRC,
                             bool(running))
        decky.logger.info("enable_inject %s: %s", appid, res)
        return res

    async def disable_inject(self, appid: int, launch_options: str, running: bool = False):
        res = await self._bg(games.disable_inject, self.ctx, appid, launch_options or "", bool(running))
        decky.logger.info("disable_inject %s: %s", appid, res)
        return res

    async def global_status(self):
        return await self._bg(games.global_status, self.ctx)

    async def global_enable(self, choice: dict):
        res = await self._bg(games.global_enable, self.ctx, choice or {})
        decky.logger.info("global_enable %s: %s", choice, res)
        return res

    async def global_disable(self):
        res = await self._bg(games.global_disable, self.ctx)
        decky.logger.info("global_disable: %s", res)
        return res

    async def restart_game_mode(self):
        decky.logger.info("restart_game_mode")
        return await self._bg(games.restart_game_mode, self.ctx)

    # --- before and after a run (the frontend calls these on Steam's app lifetime notifications) ---

    async def launch_check(self, appid: int, launch_options: str):
        return await self._bg(games.launch_check, self.ctx, appid, launch_options or "")

    async def run_result(self, appid: int, since: float):
        res = await self._bg(games.run_result, self.ctx, appid, float(since or 0))
        decky.logger.info("run_result %s: %s", appid, res)
        return res

    # --- Decky's hooks ---

    async def _main(self):
        self.ctx = report.Context(decky.DECKY_USER_HOME, journal=verify.journal_lines)
        decky.logger.info("decky-xess loaded; Steam folder: %s", self.ctx.steam_root)

    async def _unload(self):
        decky.logger.info("decky-xess unloaded")

    async def _uninstall(self):
        # the package, the wrapper and the files in Steam's folders stay until the panel removes them
        ctx = getattr(self, "ctx", None)
        decky.logger.info("decky-xess uninstalled; %s is left as it is", ctx.paths.base if ctx else "its folder")
