import json
import struct
import tempfile
import unittest
from pathlib import Path
from engine import validate_image, make_target, program, save_backup, load_backup, read_flash
from gateway_link import BASE, PAGE

class FakeFlash:
    def __init__(self,data): self.memory=bytearray(data);self.pages=[];self.writes=[];self.fail_erase=False
    def read(self,a,n): return bytes(self.memory[a-BASE:a-BASE+n])
    def erase(self,p):
        assert p>=2
        self.pages.append(p)
        if not self.fail_erase: self.memory[p*PAGE:(p+1)*PAGE]=b'\xff'*PAGE
    def write(self,a,data):
        assert a>=BASE+2048 and a+len(data)<=BASE+len(self.memory)
        self.writes.append(a);self.memory[a-BASE:a-BASE+len(data)]=data

class Tests(unittest.TestCase):
    def setUp(self):
        self.current=bytes((i%251 for i in range(16384)))
        self.image=struct.pack('<II',0x20001000,0x08000841)+b'\x66'*1500
    def test_upgrade_preserves_boot_and_tail(self):
        target=make_target(self.current,self.image);f=FakeFlash(self.current)
        program(f,self.current,target,lambda _:None,lambda _:None)
        self.assertEqual(bytes(f.memory),target)
        self.assertEqual(target[:2048],self.current[:2048])
        self.assertEqual(target[2048+len(self.image):],self.current[2048+len(self.image):])
        self.assertEqual(f.pages,[2,3])
    def test_identical_image_skips_all_writes_and_verifies(self):
        target=make_target(self.current,self.image);f=FakeFlash(target);logs=[]
        self.assertEqual(program(f,target,target,logs.append,lambda _:None),0)
        self.assertEqual(f.pages,[]);self.assertEqual(f.writes,[])
        self.assertTrue(any("FULL_FLASH_VERIFIED" in line for line in logs))
    def test_force_rewrite_identical_image(self):
        target=make_target(self.current,self.image);f=FakeFlash(target)
        program(f,target,target,lambda _:None,lambda _:None,force_rewrite=True)
        self.assertTrue(f.writes);self.assertEqual(f.memory,target)
    def test_restore_damaged_app(self):
        damaged=self.current[:2048]+b'\x00'*(16384-2048);f=FakeFlash(damaged)
        program(f,damaged,self.current,lambda _:None,lambda _:None)
        self.assertEqual(f.memory,self.current)
    def test_boot_change_refused(self):
        target=bytearray(self.current);target[1]^=1;f=FakeFlash(self.current)
        with self.assertRaises(ValueError): program(f,self.current,target,print,print)
        self.assertEqual(f.pages,[])
    def test_linked_at_zero_refused(self):
        image=struct.pack('<II',0x20001000,0x08000101)+b'\x00'*2000
        with self.assertRaises(ValueError): validate_image(image,16384)
    def test_oversize_refused(self):
        with self.assertRaises(ValueError): validate_image(self.image+b'\0'*15000,16384)
    def test_failed_erase_stops(self):
        f=FakeFlash(self.current);f.fail_erase=True
        with self.assertRaises(RuntimeError): program(f,self.current,self.current,lambda _:None,lambda _:None,force_rewrite=True)
        self.assertEqual(f.pages,[2]);self.assertEqual(f.writes,[])
    def test_stop_only_between_pages(self):
        f=FakeFlash(self.current)
        with self.assertRaises(RuntimeError):
            program(f,self.current,self.current,lambda _:None,lambda _:None,lambda:bool(f.pages),force_rewrite=True)
        self.assertEqual(f.pages,[2]);self.assertEqual(f.memory[:3072],self.current[:3072])
    def test_page_verification_catches_bad_write_without_block_readback(self):
        class BrokenWrite(FakeFlash):
            def write(self,address,data): pass
        f=BrokenWrite(self.current);target=make_target(self.current,self.image)
        with self.assertRaisesRegex(RuntimeError,'Page 2 readback verification failed'):
            program(f,self.current,target,lambda _:None,lambda _:None)
        self.assertEqual(f.pages,[2])
    def test_final_verification_includes_skipped_pages_and_bootloader(self):
        for offset in [0,6*PAGE]:
            with self.subTest(offset=offset):
                f=FakeFlash(self.current);f.memory[offset]^=1
                with self.assertRaisesRegex(RuntimeError,'Full flash verification failed'):
                    program(f,self.current,self.current,lambda _:None,lambda _:None)
                self.assertEqual(f.pages,[])
    def test_advanced_verification_read_counts(self):
        from itertools import product
        class Counted(FakeFlash):
            reads=0
            def read(self,address,count):
                self.reads+=1
                return super().read(address,count)
        target=bytearray(self.current);target[2*PAGE]^=1
        for erase,page,final in product([False,True],repeat=3):
            with self.subTest(erase=erase,page=page,final=final):
                f=Counted(self.current);logs=[]
                program(f,self.current,bytes(target),logs.append,lambda _:None,
                        verify_erase=erase,verify_page=page,verify_final=final)
                self.assertEqual(f.reads,16*erase+16*page+256*final)
                self.assertEqual(f.memory,target);self.assertEqual(f.pages,[2])
                self.assertEqual(any('FULL_FLASH_VERIFIED;' in line for line in logs),final)
    def test_final_verification_catches_bad_write_with_page_check_disabled(self):
        class Broken(FakeFlash):
            def write(self,address,data): pass
        f=Broken(self.current)
        with self.assertRaisesRegex(RuntimeError,'Full flash verification failed'):
            program(f,self.current,make_target(self.current,self.image),lambda _:None,lambda _:None,
                    verify_erase=False,verify_page=False,verify_final=True)
    def test_final_verification_reports_continuous_progress(self):
        f=FakeFlash(self.current);values=[];phases=[]
        program(f,self.current,make_target(self.current,self.image),lambda _:None,values.append,
                phase=lambda name:phases.append((name,len(values))))
        final_index=next(index for name,index in phases if name.startswith('Final'))
        self.assertGreater(len(values[final_index:]),250)
        self.assertEqual(values[-1],1.0)
        self.assertEqual(values,sorted(values))
        self.assertTrue(all(0<=v<=1 for v in values))
    def test_backup_roundtrip_and_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            manifest=save_backup(d,self.current,'COM6');self.assertEqual(load_backup(manifest),self.current)
            (manifest.parent/'original.bin').write_bytes(b'\0'*16384)
            with self.assertRaises(ValueError): load_backup(manifest)
    def test_repeated_read_mismatch(self):
        class Unstable(FakeFlash):
            def read(self,a,n):
                self.memory[0]^=1
                return super().read(a,n)
        with self.assertRaises(RuntimeError): read_flash(Unstable(self.current),16384,lambda _:None,twice=True)
    def test_32k_bounds(self):
        original=self.current*2;f=FakeFlash(original)
        target=make_target(original,self.image)
        program(f,original,target,lambda _:None,lambda _:None)
        self.assertEqual(f.pages,[2,3]);self.assertEqual(f.memory,target)
        last=bytearray(target);last[-1]^=1
        program(f,target,bytes(last),lambda _:None,lambda _:None)
        self.assertEqual(f.pages[-1],31);self.assertEqual(f.memory,last)


class WorkflowTests(unittest.TestCase):
    def test_empty_upgrade_selection_has_actionable_error(self):
        import app
        from unittest.mock import Mock,patch
        ui=Mock();ui.busy=False;ui.image.get.return_value=''
        with patch.object(app.messagebox,'showerror') as error:
            app.App.start(ui,'upgrade')
        self.assertEqual(error.call_args.args[0],'Select firmware')
        ui.remember_avrdude.assert_not_called()

    def test_gui_worker_upgrade_and_backup_before_writes(self):
        import app
        import queue
        from unittest.mock import patch
        original=bytes(i%251 for i in range(16384))
        image=struct.pack('<II',0x20001000,0x08000841)+b'\x77'*1500
        with tempfile.TemporaryDirectory() as directory:
            class Transport(FakeFlash):
                def __init__(self,port,log): super().__init__(original);self.closed=False;self.end=BASE+16384
                def open(self): pass
                def request(self,cmd,timeout=0): assert cmd=='H';return b'\x10'
                def erase(self,page):
                    assert list(Path(directory).glob('backups/*/backup.json'))
                    super().erase(page)
                def close(self): self.closed=True
            transport=Transport('',None)
            class Process:
                stdout=['Upload verified\n']
                def __enter__(self): return self
                def __exit__(self,*args): pass
                def wait(self): return 0
            class UI:
                events=queue.Queue()
                import threading
                stop=threading.Event()
                def log(self,x): pass
                def ask(self,*x): pass
                def stage(self,*x): pass
                def progress_value_fallback(self): return 0
            with patch.object(app,'DATA',Path(directory)),patch.object(app,'KNOWN_BOOT_SHA',app.sha(original[:2048])),patch.object(app,'Link',return_value=transport),patch.object(app.subprocess,'Popen',return_value=Process()):
                ui=UI();app.App.worker(ui,'upgrade','COM6',Path('avrdude.exe'),Path('avrdude.conf'),image)
            event,outcome=ui.events.get_nowait()
            while event!='finish': event,outcome=ui.events.get_nowait()
            self.assertEqual(event,'finish');self.assertTrue(outcome[0],outcome[1]);self.assertTrue(transport.closed)
            self.assertEqual(transport.memory,make_target(original,image))

if __name__=='__main__': unittest.main()
