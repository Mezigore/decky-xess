import asyncio
import functools
import os
import sys
import traceback

# The decky plugin module is located at decky-loader/plugin
# For easy intellisense checkout the decky-loader code repo
# and add the `decky-loader/plugin/imports` path to `python.analysis.extraPaths` in `.vscode/settings.json`
import decky

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "py_modules"))

from decky_xess import report, state, verify  # noqa: E402


class Plugin:
    async def _bg(self, fn, *args):
        """Runs blocking file work off Decky's event loop; errors come back as {"error": ...}."""
        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(None, functools.partial(fn, *args))
        except Exception as e:  # the panel shows the message; the log has the details
            decky.logger.error("%s failed: %s\n%s", getattr(fn, "__name__", fn), e, traceback.format_exc())
            return {"error": str(e)}

    async def list_games(self):
        return await self._bg(report.list_games, self.ctx)

    async def game_report(self, appid: int, launch_options: str, running: bool = False):
        return await self._bg(report.game_report, self.ctx, appid, launch_options or "", bool(running))

    async def get_plugin_settings(self):
        return await self._bg(state.load_plugin_settings, self.ctx.paths)

    async def set_dev_writes(self, on: bool):
        def save():
            s = state.load_plugin_settings(self.ctx.paths)
            s["dev_writes"] = bool(on)
            state.save_plugin_settings(self.ctx.paths, s)
            return s
        return await self._bg(save)

    async def _main(self):
        self.ctx = report.Context(decky.DECKY_USER_HOME, journal=verify.journal_lines)
        decky.logger.info("decky-xess loaded; Steam folder: %s", self.ctx.steam_root)

    async def _unload(self):
        decky.logger.info("decky-xess unloaded")

    async def _uninstall(self):
        # the package, the wrapper and the files in Steam's folders stay until the panel removes them
        decky.logger.info("decky-xess uninstalled; %s is left as it is", self.ctx.paths.base)
