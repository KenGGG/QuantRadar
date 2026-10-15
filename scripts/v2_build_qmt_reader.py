"""Build a pinned qmt-parser bridge; no changes to QMT or Python packages."""
import os
from pathlib import Path
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[1]

if __name__=='__main__':
    env=dict(os.environ)
    local=ROOT/'var'/'toolchain'
    cargo=shutil.which('cargo')
    if not cargo:
        cargo=str(local/'cargo'/'bin'/'cargo.exe')
        if not Path(cargo).is_file():raise SystemExit('Rust 1.90+ required: install cargo or configure the project-local var/toolchain installation')
        env['CARGO_HOME']=str(local/'cargo');env['RUSTUP_HOME']=str(local/'rustup')
        bundled=local/'rustup'/'toolchains'/'1.90.0-x86_64-pc-windows-gnu'/'lib'/'rustlib'/'x86_64-pc-windows-gnu'/'bin'/'self-contained'
        env['PATH']=str(bundled)+os.pathsep+env.get('PATH','')
        env['CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER']=str(bundled/'x86_64-w64-mingw32-gcc.exe')
        env['RUSTFLAGS']=env.get('RUSTFLAGS','')+' -C link-self-contained=yes'
        dlltools=sorted(local.glob('llvm-mingw-*/bin/llvm-dlltool.exe'))
        if dlltools:env['RUSTFLAGS']+=' -C dlltool='+str(dlltools[-1])
    target=ROOT/'var'/'qmt-reader-target'
    command=[cargo,'build','--release','--manifest-path',str(ROOT/'native'/'qmt-reader'/'Cargo.toml'),'--target-dir',str(target)]
    if (ROOT/'native'/'qmt-reader'/'Cargo.lock').exists():command.append('--locked')
    subprocess.run(command,cwd=ROOT,env=env,check=True)
    output=ROOT/'var'/'bin'/'qmt-reader.exe';output.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(target/'release'/'qmt-reader.exe',output)
    subprocess.run([str(output),'--version'],check=True)
