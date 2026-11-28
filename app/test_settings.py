import json
import tempfile
import unittest
from pathlib import Path
from settings import load_avrdude,save_avrdude

class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.exe=self.root/'AVR tools/bin/avrdude.exe';self.exe.parent.mkdir(parents=True);self.exe.write_bytes(b'example')
        conf=self.exe.parent.parent/'etc/avrdude.conf';conf.parent.mkdir();conf.write_text('example')
        self.file=self.root/'preferences/settings.json'
    def tearDown(self):self.temp.cleanup()
    def test_saved_custom_path_reused_without_discovery(self):
        save_avrdude(self.file,self.exe)
        def fail():raise AssertionError('Saved valid preference must take priority')
        self.assertEqual(load_avrdude(self.file,fail),str(self.exe.resolve()))
    def test_missing_saved_executable_falls_back(self):
        self.file.parent.mkdir();self.file.write_text(json.dumps({'avrdude_path':str(self.root/'missing.exe')}))
        self.assertEqual(load_avrdude(self.file,lambda:str(self.exe)),str(self.exe))
    def test_corrupt_file_falls_back(self):
        self.file.parent.mkdir();self.file.write_text('{bad json')
        self.assertEqual(load_avrdude(self.file,lambda:str(self.exe)),str(self.exe))
    def test_missing_config_is_not_saved(self):
        (self.exe.parent.parent/'etc/avrdude.conf').unlink()
        with self.assertRaises(ValueError):save_avrdude(self.file,self.exe)
        self.assertFalse(self.file.exists())
    def test_other_preferences_preserved(self):
        self.file.parent.mkdir();self.file.write_text(json.dumps({'another_preference':42}))
        save_avrdude(self.file,self.exe)
        self.assertEqual(json.loads(self.file.read_text())['another_preference'],42)
    def test_missing_settings_and_no_detection_returns_empty(self):
        self.assertEqual(load_avrdude(self.file,lambda:''),'')

if __name__=='__main__':unittest.main()


class AdvancedSettingsTests(unittest.TestCase):
    def test_saved_booleans_and_other_preferences_survive(self):
        from settings import save_advanced,load_advanced,save_avrdude
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);exe=root/'bin'/'avrdude.exe';conf=root/'etc'/'avrdude.conf'
            exe.parent.mkdir();conf.parent.mkdir();exe.write_bytes(b'');conf.write_text('')
            path=root/'settings.json'
            save_avrdude(path,exe)
            values={'verify_final':False,'readback_twice':True,'force_rewrite':True}
            save_advanced(path,values);save_avrdude(path,exe)
            self.assertEqual(load_advanced(path,{key:False for key in values}),values)
            self.assertEqual(json.loads(path.read_text())['avrdude_path'],str(exe.resolve()))
    def test_invalid_preferences_use_defaults(self):
        from settings import load_advanced
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'settings.json';defaults={'verify_final':True,'readback_twice':False}
            for data in ['broken','[]','{"advanced":{"verify_final":"false","readback_twice":1}}']:
                path.write_text(data);self.assertEqual(load_advanced(path,defaults),defaults)
    def test_restore_defaults_can_be_saved(self):
        from settings import save_advanced,load_advanced
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'settings.json'
            save_advanced(path,{'verify_final':False});save_advanced(path,{'verify_final':True})
            self.assertEqual(load_advanced(path,{'verify_final':False}),{'verify_final':True})
