//! Offline command discovery. Completion scripts contain only literals from
//! this executable's public synopsis, never a user's arguments or desk state.
use crate::{Outcome, USAGE, invalid, print_outcome, print_private, private_copy};
use std::{
    collections::{BTreeMap, BTreeSet},
    fmt::Write as _,
    io::{self, Write},
};

// Each public command starts a `gentrix` synopsis line. Alternatives on
// the same line repeat that command. Stop at the first positional argument:
// completion must not suggest a Gentrix verb inside a guest's argv.
fn catalogue() -> BTreeMap<&'static str, BTreeSet<&'static str>> {
    fn literal(name: &&str) -> bool {
        name.starts_with(|c: char| c.is_ascii_lowercase())
            && name.bytes().all(|c| c.is_ascii_lowercase() || c == b'-')
    }
    let mut commands = BTreeMap::new();
    for line in USAGE.lines().filter_map(|s| s.strip_prefix("gentrix ")) {
        let mut forms = line.split(" | ");
        let first = forms.next().unwrap();
        let (names, tail) = first.split_once(' ').unwrap_or((first, ""));
        for name in names.split('|').filter(literal) {
            let verbs = commands.entry(name).or_insert_with(BTreeSet::new);
            let others = forms.clone().filter_map(|s| {
                let (command, args) = s.split_once(' ')?;
                (command == name).then_some(args)
            });
            for args in std::iter::once(tail).chain(others) {
                let args = args.strip_prefix("[--file PATH] ").unwrap_or(args);
                if let Some(word) = args.split_ascii_whitespace().next() {
                    verbs.extend(word.trim_matches(['[', ']']).split('|').filter(literal));
                }
            }
        }
    }
    commands
}

fn render(shell: &str) -> String {
    let commands = catalogue();
    let names = commands.keys().copied().collect::<Vec<_>>().join(" ");
    let mut script = match shell {
        "bash" => format!(
            r#"_gentrix() {{
    local words
    COMPREPLY=()
    case $COMP_CWORD in
        1) words='{names}' ;;
        2) case ${{COMP_WORDS[1]}} in
"#
        ),
        "zsh" => format!(
            r#"#compdef gentrix
_gentrix() {{
    case $CURRENT in
        2) compadd -- {names} ;;
        3) case $words[2] in
"#
        ),
        _ => format!(
            "complete -c gentrix -f -n 'test (count (commandline -opc)) -eq 1' -a '{names}'\n"
        ),
    };
    for (name, verbs) in commands {
        if verbs.is_empty() {
            continue;
        }
        let verbs = verbs.into_iter().collect::<Vec<_>>().join(" ");
        match shell {
            "bash" => writeln!(script, "            {name}) words='{verbs}' ;;"),
            "zsh" => writeln!(script, "            {name}) compadd -- {verbs} ;;"),
            _ => writeln!(script, "complete -c gentrix -f -n 'test (count (commandline -opc)) -eq 2; and test (commandline -opc)[2] = {name}' -a '{verbs}'"),
        }
        .unwrap();
    }
    script.push_str(match shell {
        "bash" => {
            r#"            *) return 0 ;;
        esac ;;
        *) return 0 ;;
    esac
    local word
    for word in $words; do
        [[ $word == "${COMP_WORDS[COMP_CWORD]}"* ]] && COMPREPLY+=("$word")
    done
    return 0
}
complete -F _gentrix gentrix
"#
        }
        "zsh" => {
            r#"        esac ;;
    esac
}
if [[ $ZSH_EVAL_CONTEXT == *:file ]]; then
    compdef _gentrix gentrix
else
    _gentrix "$@"
fi
"#
        }
        _ => "",
    });
    script
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    let Some((shell, rest)) = args.split_first() else {
        return Err(invalid());
    };
    let name = match shell.as_str() {
        "bash" => "gentrix",
        "zsh" => "_gentrix",
        "fish" => "gentrix.fish",
        _ => return Err(invalid()),
    };
    let (directory, approval) = match rest {
        [] => return io::stdout().lock().write_all(render(shell).as_bytes()),
        [op, directory] if op == "review" => (directory, None),
        [op, directory, token] if op == "install" => (directory, Some(token.as_str())),
        _ => return Err(invalid()),
    };
    let script = render(shell);
    match private_copy::publish(
        directory,
        approval,
        script.as_bytes(),
        name,
        b"gentrix.v1.completions\0",
    ) {
        Ok(mut result) => {
            result["shell"] = shell.as_str().into();
            print_private(&result)
        }
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}
