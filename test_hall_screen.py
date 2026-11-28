import os
from unittest import TestCase
from unittest.mock import patch
from hall_screen import Kiosk, Receiver


class OwnershipTest(TestCase):
    def test_owner_reserves_only_its_address_until_timeout(self):
        panel = Receiver("a" * 32, "Feld 1", 5005)
        frame = {"controller":"1"*32, "display": panel.id, "view":"game"}
        self.assertFalse(panel.accept(dict(frame,display="b"*32),"first",0,False))
        self.assertTrue(panel.accept(frame,"first",0,False))
        self.assertFalse(panel.accept(frame,"second",1,False))
        self.assertFalse(panel.accept(dict(frame,controller="2"*32),"first",2,False))
        self.assertEqual(panel.beacon(2)["owner"],frame["controller"])
        self.assertTrue(panel.accept(dict(frame,controller="2"*32),"second",4,False))
        self.assertFalse(panel.accept({},"old",5,True))
        self.assertFalse(panel.accept({},"old",8,False))
        self.assertTrue(panel.accept({},"old",8,True))

    @patch.dict(os.environ, {"RADBALL_KIOSK_URL":"https://portal.example/veranstaltungen/145/bildschirm/"})
    def test_remote_event_uses_locally_configured_origin(self):
        k = Kiosk("test")
        self.assertEqual(k.for_event(17),"https://portal.example/veranstaltungen/17/bildschirm/")
        self.assertEqual(k.for_event("https://elsewhere.example/"),"")
