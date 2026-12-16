import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2

from core import hub_main, launch
from core.catalog import build_entries

CONFIG = json.loads((hub_main.HUB/"apps.json").read_text(encoding="utf-8"))


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.entries = build_entries(CONFIG)
        self.lay = hub_main.layout(self.entries)

    def test_every_effect_of_every_app_is_listed_once(self):
        got = [(e.app_id, e.args) for e in self.entries]
        self.assertEqual(len(got), len(set(got)))
        by_app = {a: [e.label for e in self.entries if e.app_id == a] for a in CONFIG["apps"]}
        self.assertEqual(by_app["vanish"], ["Normal", "Naruto", "Particles", "Goku", "Itachi"])
        self.assertEqual(by_app["memes"], ["Meme", "Gojo", "Sukuna"])
        self.assertEqual(by_app["gta"], ["Wasted", "Wanted"])
        self.assertEqual(by_app["crow"], ["Itachi Genjutsu"])

    def test_cards_have_unique_keys_and_fit_the_window(self):
        keys = [k for _, k, _ in self.lay["cards"]]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertFalse(set(keys) & {"0", "p", "q", "v", "r", "m", "f", "l"})   # reserved for the panel / effects
        for rects in ([c[2] for c in self.lay["cards"]], [b[2] for b in self.lay["buttons"]],
                      [self.lay["camera"], self.lay["preview"]]):
            for x1, y1, x2, y2 in rects:
                self.assertLessEqual(x2, self.lay["width"])
                self.assertLessEqual(y2, self.lay["height"])

    def test_clicks_map_to_actions(self):
        for entry, _, (x1, y1, x2, y2) in self.lay["cards"]:
            self.assertEqual(hub_main.action_at(self.lay, (x1+x2)//2, (y1+y2)//2), ("select", entry))
        x1, y1, x2, y2 = self.lay["camera"]
        self.assertEqual(hub_main.action_at(self.lay, x1+5, y1+5), ("camera", None))
        x1, y1, x2, y2 = self.lay["preview"]
        self.assertEqual(hub_main.action_at(self.lay, x1+5, y1+5), ("preview", None))
        for _, key, (x1, y1, x2, y2) in self.lay["buttons"]:
            self.assertEqual(hub_main.action_at(self.lay, x1+3, y1+3), ("key", key))
        self.assertIsNone(hub_main.action_at(self.lay, 0, 0))

    def test_keys_map_to_actions(self):
        act = lambda ch: hub_main.action_for_key(self.lay, ord(ch) if isinstance(ch, str) else ch)  # noqa: E731
        self.assertEqual(act("1")[1].label, "Normal")
        self.assertEqual(act("B")[1].app_id, "crow")
        self.assertEqual(act("0"), ("camera", None))
        self.assertEqual(act("p"), ("preview", None))
        self.assertEqual(act(" "), ("key", " "))
        self.assertEqual(act("v"), ("key", "v"))
        self.assertEqual(act("Q"), ("quit", None))
        self.assertEqual(act(27), ("quit", None))
        self.assertIsNone(act(255))
        self.assertIsNone(act("z"))


class PanelActionTests(unittest.TestCase):
    def test_actions_are_routed_to_the_broker(self):
        broker = Mock(entries=build_entries(CONFIG), preview=True)
        panel = hub_main.Panel(broker)
        entry = broker.entries[0]
        self.assertTrue(panel.act("select", entry))
        broker.select.assert_called_with(entry)
        self.assertTrue(panel.act("camera", None))
        broker.select.assert_called_with(None)
        self.assertTrue(panel.act("preview", None))
        broker.set_preview.assert_called_with(False)
        self.assertTrue(panel.act("key", " "))
        broker.send_key.assert_called_with(" ")
        self.assertFalse(panel.act("quit", None))

    def test_drawing_reflects_active_and_starting_effects(self):
        broker = Mock(entries=build_entries(CONFIG), preview=True)
        broker.status.return_value = dict(active=broker.entries[3], starting=broker.entries[6], source="app",
                                          cam_fps=30.0, out_fps=30.0, device="OBS Virtual Camera", vcam_error="",
                                          preview=False, message="", camera_ok=True)
        image = hub_main.Panel(broker).draw()
        self.assertEqual(image.shape[:2][::-1], (hub_main.layout(broker.entries)["width"],
                                                 hub_main.layout(broker.entries)["height"]))
        broker.status.return_value["active"] = None
        broker.status.return_value["starting"] = None
        broker.status.return_value["message"] = "algo falhou"
        self.assertEqual(hub_main.Panel(broker).draw().ndim, 3)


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
