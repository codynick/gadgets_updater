"""CJP technician updater: Windows GUI, bundled Uno gateway, backup and restore."""
import json
import os
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from serial.tools import list_ports
from gateway_link import BASE, Link
from engine import validate_image, read_flash, save_backup, load_backup, make_target, program, sha
from firmware_store import scan, add_file
from profiles import identify_bootloader, mismatch_summary
from settings import load_avrdude, save_avrdude, valid_avrdude, load_advanced, save_advanced

ASSETS=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))
DATA=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'CJP Upgrader'
SETTINGS=DATA/'settings.json'
PROJECT=Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent.parent
FIRMWARE=PROJECT/'firmware'

def find_avrdude():
    root=Path(os.environ.get('LOCALAPPDATA',''))/'Arduino15/packages'
    choices=list(root.glob('arduino/tools/avrdude/*/bin/avrdude.exe'))
    choices+=list(root.glob('MiniCore/tools/avrdude/*/bin/avrdude.exe'))
    return next((str(p) for p in reversed(sorted(choices)) if valid_avrdude(p)),'')

READ_DEFAULTS={'backup_twice':True,'verify_erase':True,'verify_page':True,'verify_final':True,'detect_twice':True}

def describe_device(port,size,profile='Not checked yet'):
    suggestion='STM32F030F4 class (16 KB)' if size==16384 else 'STM32F030K6 class (32 KB)'
    return (f'CJP port: {port}  |  Chip PID: 0x0444\n'
            f'Main flash: {size//1024} KB ({size:,} bytes)  |  Application capacity: {size-2048:,} bytes\n'
            f'Suggested MCU: {suggestion} — capacity-based suggestion; exact package unconfirmed\n'
            f'Bootloader: {profile}\n'
            'Gadget function (PIR / DFPlayer / seven-segment): unknown. Select firmware for the actual gadget.')

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('CodyNick Gadgets Updater v4.7')
        width=min(1000,self.winfo_screenwidth()-80);height=min(680,self.winfo_screenheight()-140)
        self.geometry(f'{width}x{height}');self.minsize(min(760,width),min(480,height))
        self.events=queue.Queue();self.busy=False;self.stop=threading.Event();self.logfile=None
        self.port=tk.StringVar();self.image=tk.StringVar();self.avr=tk.StringVar(value=load_avrdude(SETTINGS,find_avrdude))
        saved=load_advanced(SETTINGS,dict(READ_DEFAULTS,readback_twice=False,force_rewrite=False))
        self.read_options={key:saved[key] for key in READ_DEFAULTS}
        self.advanced_summary=tk.StringVar(value='Verification: default checks enabled')
        self.force_rewrite=tk.BooleanVar(value=saved['force_rewrite'])
        self.verify_readback=tk.BooleanVar(value=saved['readback_twice'])
        self.update_advanced_summary()
        self.catalog_choice=tk.StringVar();self.add_to_catalog=tk.BooleanVar(value=False)
        self.firmware_info=tk.StringVar(value='Choose firmware from the local folder or browse a BIN.')
        self.status=tk.StringVar(value='Select the CJP COM port and application BIN.')
        viewport=ttk.Frame(self);viewport.pack(fill='both',expand=True)
        canvas=tk.Canvas(viewport,highlightthickness=0)
        page_scroll=ttk.Scrollbar(viewport,orient='vertical',command=canvas.yview)
        canvas.configure(yscrollcommand=page_scroll.set)
        page_scroll.pack(side='right',fill='y');canvas.pack(side='left',fill='both',expand=True)
        main=ttk.Frame(canvas,padding=10)
        content=canvas.create_window((0,0),window=main,anchor='nw')
        def fit_content(event=None):
            canvas.itemconfigure(content,width=canvas.winfo_width(),height=max(main.winfo_reqheight(),canvas.winfo_height()))
            canvas.configure(scrollregion=canvas.bbox('all'))
        main.bind('<Configure>',fit_content);canvas.bind('<Configure>',fit_content)
        self.bind('<MouseWheel>',lambda event: canvas.yview_scroll(-int(event.delta/120),'units') if event.widget.winfo_class()!='Text' else None)
        ttk.Label(main,text='CodyNick Gadgets Updater',font=('Segoe UI',16,'bold')).pack(anchor='w')
        ttk.Label(main,text='Application address: 0x08000800  •  Automatic backup  •  Bootloader preserved').pack(anchor='w',pady=(2,6))
        row=ttk.Frame(main);row.pack(fill='x',pady=3)
        ttk.Label(row,text='CJP port',width=15).pack(side='left')
        self.ports=ttk.Combobox(row,textvariable=self.port,state='readonly',width=45);self.ports.pack(side='left')
        self.refresh_button=ttk.Button(row,text='Refresh',command=self.refresh);self.refresh_button.pack(side='left',padx=8)
        self.edit_buttons=[]
        catalog_row=ttk.Frame(main);catalog_row.pack(fill='x',pady=3)
        ttk.Label(catalog_row,text='Local firmware',width=15).pack(side='left')
        self.catalog=ttk.Combobox(catalog_row,textvariable=self.catalog_choice,state='readonly')
        self.catalog.pack(side='left',fill='x',expand=True)
        self.catalog.bind('<<ComboboxSelected>>',self.choose_firmware)
        refresh_catalog=ttk.Button(catalog_row,text='Refresh list',command=self.refresh_firmware)
        refresh_catalog.pack(side='left',padx=(8,0));self.edit_buttons.append(refresh_catalog)
        for label,var,kind in [('Application BIN',self.image,'bin'),('AVRDUDE',self.avr,'exe')]:
            r=ttk.Frame(main);r.pack(fill='x',pady=3)
            ttk.Label(r,text=label,width=15).pack(side='left')
            e=ttk.Entry(r,textvariable=var,state='readonly' if kind=='bin' else 'normal');e.pack(side='left',fill='x',expand=True)
            if kind=='bin': self.bin_entry=e
            b=ttk.Button(r,text='Browse…',command=lambda v=var,k=kind:self.browse(v,k));b.pack(side='left',padx=(8,0))
            self.edit_buttons.extend([e,b])
        self.add_check=ttk.Checkbutton(main,text='Add browsed BIN to local firmware folder',variable=self.add_to_catalog,command=self.add_current_firmware)
        self.add_check.pack(anchor='w',pady=3);self.edit_buttons.append(self.add_check)
        ttk.Label(main,textvariable=self.firmware_info,wraplength=920).pack(anchor='w',pady=3)
        tools=ttk.Frame(main);tools.pack(fill='x',pady=3)
        open_firmware=ttk.Button(tools,text='Open firmware folder',command=self.open_firmware_folder)
        open_firmware.pack(side='left')
        publish=ttk.Button(tools,text='GitHub push commands…',command=self.open_github)
        publish.pack(side='left',padx=8);self.edit_buttons.extend([open_firmware,publish])
        advanced=ttk.Button(tools,text='Advanced…',command=self.open_advanced)
        advanced.pack(side='left',padx=8);self.edit_buttons.append(advanced)
        ttk.Label(main,textvariable=self.advanced_summary).pack(anchor='w')
        ttk.Label(main,text='Use an application BIN built for 0x08000800. Layout checks cannot prove firmware compatibility.',wraplength=860).pack(anchor='w',pady=3)
        r=ttk.Frame(main);r.pack(fill='x',pady=3)
        self.actions=[]
        for text,mode in [('Detect device…','detect'),('Upgrade gadget','upgrade'),('Read back…','backup'),('Restore backup…','restore')]:
            b=ttk.Button(r,text=text,command=lambda m=mode:self.start(m));b.pack(side='left',padx=(0,8));self.actions.append(b)
        self.stop_button=ttk.Button(r,text='Stop after current page',command=self.request_stop,state='disabled');self.stop_button.pack(side='right')
        ttk.Label(main,textvariable=self.status,wraplength=860,font=('Segoe UI',10,'bold')).pack(anchor='w',pady=3)
        self.progress=ttk.Progressbar(main,maximum=100);self.progress.pack(fill='x')
        panes=ttk.Panedwindow(main,orient='horizontal');panes.pack(fill='both',expand=True,pady=(6,0))
        device=ttk.LabelFrame(panes,text='Detected device information',padding=4)
        terminal=ttk.LabelFrame(panes,text='Live terminal log',padding=4)
        panes.add(device,weight=2);panes.add(terminal,weight=3)
        self.device_info=tk.Text(device,height=8,width=38,wrap='word',state='disabled',font=('Consolas',10))
        device_scroll=ttk.Scrollbar(device,command=self.device_info.yview)
        self.device_info.configure(yscrollcommand=device_scroll.set)
        device_scroll.pack(side='right',fill='y');self.device_info.pack(side='left',fill='both',expand=True)
        self.console=tk.Text(terminal,height=8,width=45,wrap='word',bg='#14212b',fg='#e0edf5',font=('Consolas',10),state='disabled')
        scroll=ttk.Scrollbar(terminal,command=self.console.yview);self.console.configure(yscrollcommand=scroll.set)
        self.console.pack(side='left',fill='both',expand=True);scroll.pack(side='right',fill='y')
        ttk.Button(main,text='Open backups and logs',command=self.open_data).pack(anchor='e',pady=(8,0))
        self.protocol('WM_DELETE_WINDOW',self.close_app);self.refresh();self.refresh_firmware();self.after(80,self.poll)

    def update_advanced_summary(self):
        disabled=[name for key,name in [('backup_twice','backup comparison'),('verify_erase','blank-page check'),('verify_page','page check'),('verify_final','final check'),('detect_twice','detection comparison')] if not self.read_options[key]]
        self.advanced_summary.set('Checks disabled: '+', '.join(disabled) if disabled else 'Verification: default checks enabled')

    def open_advanced(self):
        if self.busy: return
        window=tk.Toplevel(self);window.title('Advanced readback options');window.transient(self);window.resizable(False,False)
        panel=ttk.Frame(window,padding=14);panel.pack(fill='both',expand=True)
        ttk.Label(panel,text='Upgrade and restore',font=('Segoe UI',10,'bold')).pack(anchor='w')
        draft={key:tk.BooleanVar(value=value) for key,value in self.read_options.items()}
        for key,label in [('backup_twice','Read the recovery backup twice and compare'),('verify_erase','Read each erased page to confirm it is blank'),('verify_page','Read each written page once to verify it'),('verify_final','Read the entire flash once after completion')]:
            ttk.Checkbutton(panel,text=label,variable=draft[key]).pack(anchor='w',pady=2)
        ttk.Separator(panel).pack(fill='x',pady=8)
        readback=tk.BooleanVar(value=self.verify_readback.get())
        force=tk.BooleanVar(value=self.force_rewrite.get())
        ttk.Checkbutton(panel,text='Read back only: read twice and compare',variable=readback).pack(anchor='w',pady=2)
        ttk.Checkbutton(panel,text='Detect device: read bootloader twice and compare',variable=draft['detect_twice']).pack(anchor='w',pady=2)
        ttk.Checkbutton(panel,text='Force rewrite all application pages',variable=force).pack(anchor='w',pady=2)
        ttk.Label(panel,text='Disabling checks reduces error detection. A recovery backup is always saved.\nOne initial flash read is required to preserve existing data and compare pages.\nTransport checks and bootloader write protection stay enabled.\nApply saves these settings for the next run.',wraplength=480).pack(anchor='w',pady=10)
        buttons=ttk.Frame(panel);buttons.pack(fill='x')
        def defaults():
            for key,value in READ_DEFAULTS.items(): draft[key].set(value)
            readback.set(False);force.set(False)
        def apply():
            selected={key:value.get() for key,value in draft.items()}
            try:
                save_advanced(SETTINGS,dict(selected,readback_twice=readback.get(),force_rewrite=force.get()))
            except (OSError,ValueError) as exc:
                messagebox.showerror('Cannot save advanced settings',str(exc),parent=window);return
            self.read_options=selected
            self.verify_readback.set(readback.get());self.force_rewrite.set(force.get())
            self.update_advanced_summary()
            window.destroy()
        ttk.Button(buttons,text='Restore defaults',command=defaults).pack(side='left')
        ttk.Button(buttons,text='Apply',command=apply).pack(side='right')
        ttk.Button(buttons,text='Cancel',command=window.destroy).pack(side='right',padx=8)
        window.update_idletasks();window.geometry(f'+{max(0,self.winfo_rootx()+30)}+{max(0,self.winfo_rooty()+30)}');window.grab_set()

    def browse(self,var,kind):
        p=filedialog.askopenfilename(filetypes=[('BIN firmware','*.bin')] if kind=='bin' else [('AVRDUDE','avrdude.exe')])
        if not p: return
        if kind!='bin':
            if not valid_avrdude(p):
                messagebox.showerror('AVRDUDE required','Select avrdude.exe with its matching ../etc/avrdude.conf.',parent=self);return
            var.set(p);self.remember_avrdude(p);return
        try:
            data=Path(p).read_bytes();validate_image(data,32768)
            var.set(p);self.catalog_choice.set('')
            self.firmware_info.set(f'{len(data):,} bytes • External BIN • '+sha(data)[:16])
            self.add_current_firmware()
        except Exception as exc: messagebox.showerror('Cannot select firmware',str(exc),parent=self)

    def refresh_firmware(self,selected=None):
        try:
            rows=scan(FIRMWARE)
            self.firmware_map={f'{r["name"]} — {r["path"].name}'+(' [INVALID]' if r['error'] else ''):r for r in rows}
            self.catalog['values']=list(self.firmware_map)
            match=next((label for label,r in self.firmware_map.items() if selected and r['path'].resolve()==Path(selected).resolve()),None)
            if match: self.catalog_choice.set(match);self.choose_firmware()
            elif self.catalog_choice.get() not in self.firmware_map: self.catalog_choice.set('')
        except Exception as exc: messagebox.showerror('Firmware folder',str(exc),parent=self)

    def remember_avrdude(self,path):
        try: save_avrdude(SETTINGS,path)
        except (OSError,ValueError) as exc:
            messagebox.showwarning('Cannot save AVRDUDE preference','This session can continue, but the path could not be saved:\n'+str(exc),parent=self)

    def choose_firmware(self,event=None):
        row=self.firmware_map.get(self.catalog_choice.get())
        if not row: return
        if row['error']:
            self.image.set('');self.firmware_info.set('Invalid firmware: '+row['error']);return
        self.image.set(str(row['path']))
        self.firmware_info.set(f'{row["size"]:,} bytes • SHA256 {row["sha256"][:16]} • '+row['notes'])

    def add_current_firmware(self):
        if not self.add_to_catalog.get() or not self.image.get(): return
        try:
            path,created=add_file(FIRMWARE,self.image.get())
            self.image.set(str(path));self.refresh_firmware(selected=path)
            self.log(('Added to local firmware folder: ' if created else 'Already in local firmware folder: ')+path.name)
            self.log('Local only. Use GitHub push commands to review and push when ready.')
        except Exception as exc: messagebox.showerror('Cannot add firmware',str(exc),parent=self)

    def open_firmware_folder(self):
        try:
            FIRMWARE.mkdir(parents=True,exist_ok=True)
            if os.name=='nt': os.startfile(str(FIRMWARE))
        except OSError as exc: messagebox.showerror('Firmware folder',str(exc),parent=self)

    def open_github(self):
        commands=('cd /d "'+str(PROJECT)+'"\ngit add firmware\ngit diff --cached --stat\ngit commit -m "Add gadget firmware"\ngit push')
        self.log('GitHub commands (run in Windows Command Prompt from a Git clone):\n'+commands)
        messagebox.showinfo('Push firmware using Command Prompt',
            'Run these commands from your local Git clone:\n\n'+commands+
            '\n\nReview the staged files before committing. Commands are also in the terminal log.\nA downloaded ZIP folder must first be added to a clone. See docs/GITHUB_SETUP.md.',parent=self)

    def refresh(self):
        ports=list(list_ports.comports());self.port_map={f'{p.device} — {p.description}':p.device for p in ports}
        self.ports['values']=list(self.port_map)
        if self.port.get() not in self.port_map: self.port.set(next(iter(self.port_map),''))

    def open_data(self):
        DATA.mkdir(parents=True,exist_ok=True)
        if os.name=='nt': os.startfile(str(DATA))

    def log(self,text): self.events.put(('log',str(text)))
    def stage(self,text,pct): self.events.put(('stage',(text,pct)))
    def ask(self,title,text):
        done=threading.Event();answer=[]
        self.events.put(('ask',(title,text,done,answer)));done.wait()
        if not answer[0]: raise RuntimeError('Cancelled before continuing.')

    def poll(self):
        try:
            while True:
                kind,data=self.events.get_nowait()
                if kind=='log':
                    self.console.configure(state='normal');self.console.insert('end',data+'\n');self.console.see('end');self.console.configure(state='disabled')
                    if self.logfile: self.logfile.write(data+'\n');self.logfile.flush()
                    if 'CONNECT GADGET NOW' in data: self.status.set('CONNECT GADGET NOW — waiting for the gadget…')
                elif kind=='device':
                    self.device_info.configure(state='normal');self.device_info.delete('1.0','end')
                    self.device_info.insert('1.0',data);self.device_info.configure(state='disabled')
                elif kind=='stage': self.status.set(data[0]);self.progress['value']=data[1]
                elif kind=='ask':
                    title,text,done,answer=data;answer.append(messagebox.askokcancel(title,text,parent=self));done.set()
                elif kind=='finish':
                    ok,text=data;self.set_busy(False)
                    if ok:
                        self.progress.configure(mode='determinate',maximum=100,value=100)
                        self.update_idletasks()
                    if self.logfile: self.logfile.close();self.logfile=None
                    if ok: messagebox.showinfo('Completed',text,parent=self)
                    else: messagebox.showerror('Stopped',text,parent=self)
        except queue.Empty: pass
        self.after(80,self.poll)

    def set_busy(self,value):
        self.busy=value
        for b in self.actions+self.edit_buttons+[self.refresh_button]: b.configure(state='disabled' if value else 'normal')
        self.ports.configure(state='disabled' if value else 'readonly')
        self.catalog.configure(state='disabled' if value else 'readonly')
        self.bin_entry.configure(state='disabled' if value else 'readonly')
        self.stop_button.configure(state='normal' if value else 'disabled')

    def request_stop(self):
        self.stop.set();self.stop_button.configure(state='disabled');self.log('Stop requested. A page already being programmed will finish first.')

    def close_app(self):
        if self.busy: messagebox.showinfo('Operation active','Wait for completion or use Stop after current page.',parent=self)
        else: self.destroy()

    def start(self,mode):
        if self.busy: return
        if mode=='upgrade' and (not self.image.get().strip() or not Path(self.image.get()).is_file()):
            messagebox.showerror('Select firmware','Select an application BIN from Local firmware or use Browse before upgrading.',parent=self);return
        port=self.port_map.get(self.port.get())
        if not port: messagebox.showerror('Select port','Select the CJP COM port.');return
        avr=Path(self.avr.get())
        conf=avr.parent.parent/'etc/avrdude.conf'
        if not avr.is_file() or not conf.is_file():
            messagebox.showerror('AVRDUDE required','Browse to avrdude.exe from your Arduino installation. Its matching etc/avrdude.conf must exist.');return
        self.remember_avrdude(avr)
        source=None;readback_path=None
        try:
            if mode=='backup':
                readback_path=filedialog.asksaveasfilename(title='Save full-flash readback',defaultextension='.bin',initialfile='gadget_readback.bin',filetypes=[('Full flash BIN','*.bin')])
                if not readback_path: return
            if mode=='upgrade':
                source=Path(self.image.get()).read_bytes();validate_image(source,32768)
                selected=Path(self.image.get()).resolve()
                if selected.parent==FIRMWARE.resolve():
                    row=next((r for r in scan(FIRMWARE) if r['path'].resolve()==selected),None)
                    if not row or row['error'] or row.get('sha256')!=sha(source):
                        raise ValueError('Firmware catalog integrity check failed. Refresh the firmware list.')
            elif mode=='restore':
                p=filedialog.askopenfilename(title='Select this gadget’s backup.json',filetypes=[('CJP backup','backup.json')])
                if not p: return
                source=load_backup(p)
                if not messagebox.askokcancel('Restore selected backup','Use only the backup belonging to this physical gadget.\n\n'+p+'\n\nIts application will be restored; its bootloader will be preserved.'): return
            DATA.mkdir(parents=True,exist_ok=True);(DATA/'logs').mkdir(exist_ok=True)
            self.logfile=(DATA/'logs'/(datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.txt')).open('x',encoding='utf-8')
        except Exception as exc: messagebox.showerror('Cannot start',str(exc));return
        self.events.put(('device','Detection pending — connect the gadget when prompted.'))
        self.stop.clear();self.progress['value']=0;self.set_busy(True)
        threading.Thread(target=self.worker,args=(mode,port,avr,conf,source,readback_path,self.verify_readback.get(),self.force_rewrite.get(),dict(self.read_options)),daemon=True).start()

    def worker(self,mode,port,avr,conf,source,readback_path=None,verify_readback=False,force_rewrite=False,read_options=None):
        options=dict(READ_DEFAULTS)
        if read_options is not None: options.update(read_options)
        started=time.monotonic()
        link=None;backup_path=None;writing=False;outcome=None
        try:
            self.log('CodyNick Gadgets Updater v4.7 — '+mode.upper())
            self.log('READ_OPTIONS: '+json.dumps(dict(options,readback_twice=verify_readback,force_rewrite=force_rewrite),sort_keys=True))
            self.ask('Disconnect gadget','Disconnect the gadget from CJP. Leave CJP connected by USB.\nClose Arduino Serial Monitor and other serial programs.\n\nClick OK to prepare the CJP automatically.')
            if self.stop.is_set(): raise RuntimeError('Stopped before programming.')
            self.stage('Preparing CJP gateway…',2)
            command=[str(avr),'-C',str(conf),'-p','atmega328p','-c','arduino','-P',port,'-b','115200','-D','-U','flash:w:'+str(ASSETS/'gateway_v8.hex')+':i']
            with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
                for line in proc.stdout: self.log(line.rstrip())
                if proc.wait()!=0: raise RuntimeError('CJP gateway upload failed. Check COM port and close other serial applications.')
            if self.stop.is_set(): raise RuntimeError('Stopped before gadget programming.')
            self.stage('Connecting to CJP…',8);link=Link(port,self.log);link.open()
            self.ask('Ready to connect gadget','Keep the gadget DISCONNECTED.\n\nClick OK, then connect the gadget when the status says CONNECT GADGET NOW.')
            size=link.request('H',timeout=30)
            if size not in (b'\x10',b'\x20'): raise RuntimeError('Unsupported gadget flash size.')
            size=size[0]*1024;link.end=BASE+size;self.log(f'Detected main flash: {size} bytes; PID 0444 confirmed.')
            self.events.put(('device',describe_device(port,size)))
            if mode=='detect':
                self.stage('Reading bootloader identification…',40)
                boot=read_flash(link,2048,lambda f:self.stage('Reading bootloader identification…',40+f*55),twice=options['detect_twice'])
                profile=identify_bootloader(boot,KNOWN_BOOT_SHA)
                self.events.put(('device',describe_device(port,size,profile or 'Unrecognized')))
                self.log('BOOTLOADER_PROFILE: '+(profile or 'Unrecognized'))
                self.stage('Device detection complete.',100)
                outcome=(True,'Device information is shown in the text box. No gadget erase/write was sent.');return
            if mode=='upgrade': validate_image(source,size)
            if mode=='restore' and len(source)!=size: raise RuntimeError('Backup/device flash sizes differ.')
            twice=verify_readback if mode=='backup' else options['backup_twice']
            read_label='Reading backup — each block read twice…' if twice else 'Fast readback — one read per block…'
            self.log('READ_MODE: '+('double read and comparison' if twice else 'single read; transport CRC and saved-file check'))
            self.stage(read_label,12)
            read_span=83 if mode=='backup' else 33
            current=read_flash(link,size,lambda f:self.stage(read_label,12+f*read_span),twice=twice)
            backup_path=save_backup(DATA/'backups',current,port);self.log('BACKUP_SAVED_AND_VERIFIED: '+str(backup_path))
            profile=identify_bootloader(current[:2048],KNOWN_BOOT_SHA)
            self.events.put(('device',describe_device(port,size,profile or 'Unrecognized')))
            self.log('BOOTLOADER_PROFILE: '+(profile or 'Unrecognized — read-only backup permitted'))
            if not profile:self.log(mismatch_summary(current[:2048]))
            if mode=='backup':
                if readback_path:
                    with Path(readback_path).open('wb') as f:
                        f.write(current);f.flush();os.fsync(f.fileno())
                    if Path(readback_path).read_bytes()!=current: raise RuntimeError('Readback export verification failed. Recovery backup: '+str(backup_path))
                    self.log('READBACK_FILE_SAVED_AND_VERIFIED: '+str(readback_path))
                self.stage('Readback complete.',100);outcome=(True,'Readback complete.');return
            if not profile:
                raise RuntimeError('Bootloader matches neither recognized profile. No gadget erase/write was sent.\nBackup saved: '+str(backup_path)+'\n'+mismatch_summary(current[:2048]))
            target=make_target(current,source) if mode=='upgrade' else source
            if target[:2048]!=current[:2048]: raise RuntimeError('Selected backup bootloader differs. Restore refused.')
            if self.stop.is_set(): raise RuntimeError('Stopped before gadget erase/write.')
            writing=True
            progress_label=['Programming application pages…']
            def programming_phase(text):
                progress_label[0]=text
                self.stage(text,79.3 if text.startswith('Final') else 45)
            changed=program(link,current,target,self.log,lambda f:self.stage(progress_label[0],45+f*49),self.stop.is_set,force_rewrite=force_rewrite,verify_erase=options['verify_erase'],verify_page=options['verify_page'],verify_final=options['verify_final'],phase=programming_phase)
            verification='Full flash verification passed.' if options['verify_final'] else ('Written-page verification passed; final full-flash check disabled.' if options['verify_page'] else 'Write commands completed; written data was not read back.')
            checks='Backup comparison: '+('on' if twice else 'off')+'; blank-page check: '+('on' if options['verify_erase'] else 'off')
            self.stage('Completed — '+verification,100)
            self.log('SUCCESS. Disconnect gadget from CJP and reconnect to its normal controller to test operation.')
            result='Already up to date.' if changed==0 else 'Update complete.'
            if options['verify_final']: result+=' Full flash verified.'
            elif options['verify_page']: result+=' Page checks passed; final check off.'
            else: result+=' Data not read back.'
            self.log(verification+' '+checks+' BACKUP: '+str(backup_path))
            outcome=(True,result)
        except Exception as exc:
            self.events.put(('device','Operation stopped: '+str(exc)+'\nRun Detect device again to refresh the information.'))
            self.log('STOPPED: '+str(exc));self.stage('Stopped — see terminal log.',self.progress_value_fallback())
            text=str(exc)
            if writing: text+='\n\nDisconnect the gadget. Click Restore backup and select:\n'+str(backup_path)+'\n\nFollow the connection prompts. If restore fails, stop and retain the log.'
            else: text+='\n\nNo gadget erase/write was started.'
            self.log(text)
            outcome=(False,str(exc).splitlines()[0][:160]+'\nSee live log for details.')
        finally:
            try:
                if link: link.close()
            finally:
                if outcome:
                    if mode in ('backup','upgrade','restore'):
                        elapsed=max(0,time.monotonic()-started)
                        minutes,seconds=divmod(round(elapsed,1),60)
                        timing=f'Elapsed time: {int(minutes)}m {seconds:04.1f}s'
                        self.log(timing);outcome=(outcome[0],outcome[1]+'\n\n'+timing)
                    self.events.put(('finish',outcome))

    def progress_value_fallback(self): return 0

# Profile of the bootloader verified in both supplied gadget backups.
KNOWN_BOOT_SHA = 'bc7dec5d694bba178dd8948b314ad2c66be008a9ba74382d1dc0f0f53fce7e1c'

if __name__=='__main__': App().mainloop()
