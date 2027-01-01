//! Everything that differs by operating system, in one place.
//!
//! The plain file operations every module shares are here for their open flags.
//!
//! The decision of what to do on each OS lives in pure functions that take their inputs (`python_for`), so they are tested on
//! every host. The `#[cfg]` wrappers only call the C library; a failure falls back to offset 0, as the Unix error path does.

use std::fs::File;
use std::io::Write;
use std::path::{Path, PathBuf};

/// The OS family a decision is made for.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Os {
    Unix,
    Windows,
}

/// The family this binary was compiled for.
pub(crate) const OS: Os = if cfg!(windows) { Os::Windows } else { Os::Unix };

/// The interpreter the Python fallback is spawned with.
///
/// `python3` on Windows too: the Python rows of `hooks.json` (SessionStart's install among them) start `python3`, so a
/// machine the plugin runs on has one, while `python` may be missing or only the Microsoft Store stub.
pub(crate) fn python_for(os: Os) -> &'static str {
    match os {
        Os::Unix | Os::Windows => "python3",
    }
}

/// The command that starts the Python interpreter on this OS.
pub(crate) fn python_cmd() -> &'static str {
    python_for(OS)
}

/// The user's home folder: `USERPROFILE` on Windows, `HOME` elsewhere. `None` when the variable is unset or empty.
pub(crate) fn home_dir() -> Option<std::path::PathBuf> {
    let name = match OS {
        Os::Windows => "USERPROFILE",
        Os::Unix => "HOME",
    };
    std::env::var_os(name).filter(|h| !h.is_empty()).map(std::path::PathBuf::from)
}

/// Offset east of UTC in seconds of the local zone at `epoch_s`; 0 when the C library cannot say.
#[cfg(unix)]
#[allow(unsafe_code)]
pub(crate) fn local_offset(epoch_s: i64) -> i64 {
    #[repr(C)]
    struct Tm {
        sec: i32,
        min: i32,
        hour: i32,
        mday: i32,
        mon: i32,
        year: i32,
        wday: i32,
        yday: i32,
        isdst: i32,
        gmtoff: i64,
        zone: *const u8,
    }
    extern "C" {
        fn localtime_r(t: *const i64, out: *mut Tm) -> *mut Tm;
    }
    let mut tm = Tm { sec: 0, min: 0, hour: 0, mday: 0, mon: 0, year: 0, wday: 0, yday: 0, isdst: 0, gmtoff: 0, zone: std::ptr::null() };
    // SAFETY: `tm` is a valid, writable struct with the layout of C's `struct tm` on macOS and Linux (nine ints, then a long and a pointer); `localtime_r` only writes into it.
    let ok = unsafe { !localtime_r(&epoch_s, &mut tm).is_null() };
    if ok {
        tm.gmtoff
    } else {
        0
    }
}

/// Offset east of UTC in seconds of the local zone at `epoch_s`; 0 when the C runtime cannot say.
///
/// The MSVC CRT has no `tm_gmtoff`: the local broken-down time read back as if it were UTC (`_mkgmtime64`) differs from `epoch_s` by the offset.
#[cfg(windows)]
#[allow(unsafe_code)]
pub(crate) fn local_offset(epoch_s: i64) -> i64 {
    #[repr(C)]
    struct Tm {
        sec: i32,
        min: i32,
        hour: i32,
        mday: i32,
        mon: i32,
        year: i32,
        wday: i32,
        yday: i32,
        isdst: i32,
    }
    extern "C" {
        fn _localtime64_s(out: *mut Tm, t: *const i64) -> i32;
        fn _mkgmtime64(tm: *mut Tm) -> i64;
    }
    let mut tm = Tm { sec: 0, min: 0, hour: 0, mday: 0, mon: 0, year: 0, wday: 0, yday: 0, isdst: 0 };
    // SAFETY: `tm` is a valid, writable struct with the layout of the CRT's `struct tm` (nine ints); `_localtime64_s` only writes into it and reads `epoch_s`.
    let status = unsafe { _localtime64_s(&mut tm, &epoch_s) };
    if status != 0 {
        return 0;
    }
    // SAFETY: `tm` was filled by `_localtime64_s` above; `_mkgmtime64` reads it and may normalise its fields.
    let as_utc = unsafe { _mkgmtime64(&mut tm) };
    if as_utc == -1 {
        0
    } else {
        as_utc - epoch_s
    }
}

/// True when `path` is missing or a regular file: not a symlink, not a FIFO, not a folder.
pub(crate) fn plain_file(path: &Path) -> bool {
    match std::fs::symlink_metadata(path) {
        Ok(m) => m.is_file(),
        Err(e) => e.kind() == std::io::ErrorKind::NotFound,
    }
}

/// `O_NOFOLLOW | O_NONBLOCK` of the host, or 0 where this build does not know them (the regular-file check after the open still holds).
#[cfg(all(unix, any(target_os = "macos", target_os = "ios")))]
const OPEN_SAFE: i32 = 0x0100 | 0x0004;
#[cfg(all(unix, target_os = "linux", any(target_arch = "x86_64", target_arch = "x86")))]
const OPEN_SAFE: i32 = 0o400_000 | 0o4000;
#[cfg(all(unix, target_os = "linux", any(target_arch = "aarch64", target_arch = "arm")))]
const OPEN_SAFE: i32 = 0o100_000 | 0o4000;
#[cfg(all(unix, not(any(target_os = "macos", target_os = "ios", all(target_os = "linux", any(target_arch = "x86_64", target_arch = "x86", target_arch = "aarch64", target_arch = "arm"))))))]
const OPEN_SAFE: i32 = 0;

/// Opens a regular file that is not reached through a symlink and cannot block (a FIFO is refused). A file it creates is the owner's alone, like the host's transcripts.
pub(crate) fn plain_open(path: &Path, write: bool, create: bool) -> std::io::Result<File> {
    let mut o = std::fs::OpenOptions::new();
    o.read(true).write(write).create(create).truncate(false);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        o.mode(0o600).custom_flags(OPEN_SAFE);
    }
    let f = o.open(path)?;
    if !f.metadata()?.is_file() {
        return Err(std::io::Error::other("not a regular file"));
    }
    Ok(f)
}

/// Puts `bytes` at `path` in one step: a reader sees the old file or the new one. The file is the owner's alone.
pub(crate) fn replace(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let tmp = PathBuf::from(format!("{}.{}.tmp", path.to_string_lossy(), std::process::id()));
    let _ = std::fs::remove_file(&tmp);
    let mut o = std::fs::OpenOptions::new();
    o.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        o.mode(0o600).custom_flags(OPEN_SAFE & !0x0004 & !0o4000);
    }
    o.open(&tmp)?.write_all(bytes)?;
    std::fs::rename(&tmp, path)
}

/// The names of the entries of a folder; none when it is not a folder.
pub(crate) fn names(dir: &Path) -> Vec<String> {
    let Ok(entries) = std::fs::read_dir(dir) else { return Vec::new() };
    let mut names: Vec<String> = entries.filter_map(Result::ok).filter_map(|e| e.file_name().into_string().ok()).collect();
    names.sort();
    names
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn python_names() {
        assert_eq!(python_for(Os::Unix), "python3");
        assert_eq!(python_for(Os::Windows), "python3");
    }

    #[test]
    fn host_family_matches_its_wrappers() {
        assert_eq!(python_cmd(), python_for(OS));
        assert_eq!(OS == Os::Windows, cfg!(windows));
    }

    #[test]
    fn local_offset_is_a_sane_zone_offset() {
        let off = local_offset(1_700_000_000);
        assert!((-14 * 3600..=14 * 3600).contains(&off));
    }
}
