//! Build the registry from public tool modules.

use std::{
    env, fs,
    io::{self, Write},
    path::PathBuf,
};

fn main() -> io::Result<()> {
    let source = PathBuf::from("src/tools");
    writeln!(
        io::stdout().lock(),
        "cargo:rerun-if-changed={}",
        source.display()
    )?;
    let out = env::var_os("OUT_DIR").ok_or_else(|| io::Error::other("OUT_DIR unavailable"))?;
    let mut registry = fs::File::create(PathBuf::from(out).join("tool_registry.rs"))?;
    let mut paths = fs::read_dir(source)?
        .map(|entry| entry.map(|item| item.path()))
        .collect::<io::Result<Vec<_>>>()?;
    paths.sort();

    let mut tools = Vec::new();
    for path in paths {
        if path.extension().is_none_or(|extension| extension != "rs") {
            continue;
        }
        let name = path
            .file_stem()
            .and_then(|stem| stem.to_str())
            .ok_or_else(|| io::Error::other("tool module must have a UTF-8 name"))?;
        if name.starts_with('_') {
            continue;
        }
        let contents = fs::read_to_string(&path)?;
        let description = contents
            .lines()
            .next()
            .and_then(|line| line.strip_prefix("//! "))
            .map(str::trim)
            .filter(|value| !value.is_empty())
            .ok_or_else(|| io::Error::other(format!("{name}: expected a module description")))?;
        let absolute = path.canonicalize()?;
        let source = absolute
            .to_str()
            .ok_or_else(|| io::Error::other("tool module must have a UTF-8 path"))?;
        writeln!(registry, "#[path = {source:?}] mod tool_{name};")?;
        tools.push((name.to_owned(), description.to_owned()));
    }

    writeln!(registry, "static TOOLS: &[Tool] = &[")?;
    for (name, description) in tools {
        writeln!(
            registry,
            "    Tool {{ name: {name:?}, command: {:?}, description: {description:?}, run: tool_{name}::run }},",
            name.replace('_', "-"),
        )?;
    }
    writeln!(registry, "];")
}
