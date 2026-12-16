import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2

from core import hub_main, launch

CONFIG = json.loads((Path(hub_main.HUB)/"apps.json").read_text(encoding="utf-8"))


class MenuModelTests(unittest.TestCase):
    def setUp(self):
        self.entries = hub_main.build_entries(CONFIG)
        self.cells, self.width, self.height = hub_main.layout(self.entries)

    def test_every_effect_of_every_app_is_listed_once(self):
        got = [(e.app_id, e.args) for e in self.entries]
        self.assertEqual(len(got), len(set(got)))
        self.assertEqual({e.app_id for e in self.entries}, set(CONFIG["apps"]))
        by_app = {a: [e.label for e in self.entries if e.app_id == a] for a in CONFIG["apps"]}
        self.assertEqual(by_app["vanish"], ["Normal", "Naruto", "Particles", "Goku", "Itachi"])
        self.assertEqual(by_app["memes"], ["Meme", "Gojo", "Sukuna"])
        self.assertEqual(by_app["gta"], ["Wasted", "Wanted"])
        self.assertEqual(by_app["crow"], ["Itachi Genjutsu"])

    def test_menu_menu_shortcuts_without_a_mode_are_not_entries(self):
        self.assertFalse([e for e in self.entries if e.app_id in ("vanish", "memes", "gta") and not e.args])

    def test_keys_are_unique_and_pick_the_matching_effect(self):
        keys = [c[1] for c in self.cells]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(hub_main.entry_for_key(self.cells, ord("1")).label, "Normal")
        self.assertEqual(hub_main.entry_for_key(self.cells, ord("B")).app_id, "crow")
        self.assertIsNone(hub_main.entry_for_key(self.cells, 255))
        self.assertIsNone(hub_main.entry_for_key(self.cells, ord("z")))

    def test_clicks_hit_the_right_card_and_cards_fit_the_window(self):
        for entry, _, (x1, y1, x2, y2) in self.cells:
            self.assertIs(hub_main.entry_at(self.cells, (x1+x2)//2, (y1+y2)//2), entry)
            self.assertLessEqual(x2, self.width)
            self.assertLessEqual(y2, self.height)
        self.assertIsNone(hub_main.entry_at(self.cells, 0, 0))

    def test_command_runs_the_app_in_its_own_virtualenv_through_the_launcher(self):
        entry = next(e for e in self.entries if e.label == "Gojo")
        cmd = hub_main.command_for(entry)
        self.assertTrue(cmd[0].endswith(r".venvs\memes\Scripts\python.exe"))
        self.assertEqual(cmd[2:], ["memes", "--mode", "gojo"])


class SupervisorTests(unittest.TestCase):
    def run_main(self, picks, codes):
        entries = hub_main.build_entries(CONFIG)
        chosen = [entries[i] if i is not None else None for i in picks]
        with patch.object(hub_main, "choose", side_effect=chosen) as menu, \
             patch.object(hub_main, "run_effect", side_effect=codes) as run, \
             patch("builtins.print"):
            result = hub_main.main()
        return result, menu, run

    def test_h_returns_to_the_menu_and_the_next_pick_runs(self):
        result, menu, run = self.run_main([0, 5, None], [hub_main.MENU_EXIT_CODE, hub_main.MENU_EXIT_CODE])
        self.assertEqual(result, 0)
        self.assertEqual([c.args[0].label for c in run.call_args_list], ["Normal", "Meme"])
        self.assertEqual(menu.call_count, 3)

    def test_quit_inside_an_app_ends_everything(self):
        result, menu, run = self.run_main([0], [0])
        self.assertEqual(result, 0)
        self.assertEqual(menu.call_count, 1)

    def test_a_crash_goes_back_to_the_menu_with_a_message(self):
        result, menu, run = self.run_main([0, None], [3])
        self.assertEqual(menu.call_count, 2)
        self.assertIn("erro", menu.call_args_list[1].args[1])

    def test_closing_the_menu_runs_nothing(self):
        result, menu, run = self.run_main([None], [])
        self.assertEqual(result, 0)
        run.assert_not_called()


class MenuKeyTests(unittest.TestCase):
    def test_h_becomes_q_and_asks_for_the_menu(self):
        launch._menu_requested = False
        original = cv2.waitKey
        try:
            with patch.object(cv2, "waitKey", Mock(side_effect=[ord("h"), -1, ord("x"), ord("H")])):
                launch.install_menu_key()
                self.assertEqual(cv2.waitKey(1), ord("q"))
                self.assertTrue(launch._menu_requested)
                launch._menu_requested = False
                self.assertEqual(cv2.waitKey(1), -1)
                self.assertEqual(cv2.waitKey(1), ord("x"))
                self.assertFalse(launch._menu_requested)
                self.assertEqual(cv2.waitKey(1), ord("q"))
        finally:
            cv2.waitKey = original
            launch._menu_requested = False


if __name__ == "__main__":
    unittest.main()
