//! StreamRAG CLI binary.
//!
//! Single binary with subcommands for hooks, queries, initialization,
//! and graph dumps.

use std::path::PathBuf;
use std::process;

use clap::{Parser, Subcommand};

// ---------------------------------------------------------------------------
// CLI structure
// ---------------------------------------------------------------------------

#[derive(Parser)]
#[command(name = "streamrag", version, about = "StreamRAG incremental code graph")]
struct Cli {
    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand)]
enum Commands {
    /// Run a hook (called by hooks.json).
    Hook {
        #[command(subcommand)]
        hook: HookCommand,
    },
    /// Query the code graph.
    Query {
        /// Natural-language or structured query string.
        query: Vec<String>,

        /// Session ID (defaults to CLAUDE_SESSION_ID env var).
        #[arg(long)]
        session: Option<String>,

        /// Output as raw JSON instead of pretty-printed.
        #[arg(long)]
        json: bool,
    },
    /// Initialize StreamRAG for a project directory.
    Init {
        /// Path to the project root.
        path: PathBuf,
    },
    /// Dump the current graph to stdout as JSON.
    Dump {
        /// Session ID (defaults to CLAUDE_SESSION_ID env var).
        #[arg(long)]
        session: Option<String>,
    },
}

#[derive(Subcommand)]
enum HookCommand {
    /// PostToolUse hook: process file changes from Edit/Write tools.
    OnFileChange,
    /// PreToolUse hook: inject code context before Read operations.
    PreReadContext,
    /// PreToolUse hook: redirect explore/grep to graph queries.
    PreExploreRedirect,
    /// UserPromptSubmit hook: enrich prompts with relationship data.
    PreUserPrompt,
    /// Stop hook: persist graph and clean up before session ends.
    PreCompact,
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/// Resolve session ID from --session flag or CLAUDE_SESSION_ID env var.
fn resolve_session(explicit: Option<&str>) -> String {
    if let Some(s) = explicit {
        return s.to_string();
    }
    std::env::var("CLAUDE_SESSION_ID").unwrap_or_else(|_| "default".to_string())
}

// ---------------------------------------------------------------------------
// Subcommand handlers
// ---------------------------------------------------------------------------

fn run_hook(hook: HookCommand) {
    let result = match hook {
        HookCommand::OnFileChange => streamrag_hooks::on_file_change::run(),
        HookCommand::PreReadContext => streamrag_hooks::pre_read_context::run(),
        HookCommand::PreExploreRedirect => streamrag_hooks::pre_explore_redirect::run(),
        HookCommand::PreUserPrompt => streamrag_hooks::pre_user_prompt::run(),
        HookCommand::PreCompact => streamrag_hooks::pre_compact::run(),
    };
    if let Err(e) = result {
        eprintln!("streamrag hook error: {}", e);
        process::exit(1);
    }
}

fn run_query(query_words: Vec<String>, session: Option<String>, json_output: bool) {
    let session_id = resolve_session(session.as_deref());
    let query_str = query_words.join(" ");

    if query_str.is_empty() {
        eprintln!("error: no query provided");
        process::exit(1);
    }

    // Load graph from disk and query directly
    match streamrag_storage::serialize::load(&session_id) {
        Ok(graph) => {
            let bridge = streamrag_core::bridge::DeltaGraphBridge::new(Some(graph), None);

            // Try NL classification first
            let cmd = streamrag_query::smart_query::classify_query(&query_str);
            match cmd {
                Some(query_cmd) => {
                    let result =
                        streamrag_query::commands::execute(&query_cmd, &bridge.graph, &bridge);
                    if json_output {
                        println!(
                            "{}",
                            serde_json::to_string(&result.data).unwrap_or_default()
                        );
                    } else {
                        println!(
                            "{}",
                            serde_json::to_string_pretty(&result.data).unwrap_or_default()
                        );
                    }
                }
                None => {
                    eprintln!("could not classify query: {}", query_str);
                    process::exit(1);
                }
            }
        }
        Err(e) => {
            eprintln!("error loading graph for session '{}': {}", session_id, e);
            process::exit(1);
        }
    }
}

fn run_init(path: PathBuf) {
    let graph_dir = streamrag_storage::paths::graph_dir();

    // Create the graph storage directory
    if let Err(e) = std::fs::create_dir_all(&graph_dir) {
        eprintln!("error creating graph directory: {}", e);
        process::exit(1);
    }

    println!("StreamRAG initialized for {}", path.display());
    println!("Graph storage: {}", graph_dir.display());
    println!();
    println!("Next steps:");
    println!("  1. Add hooks to .claude/hooks.json");
    println!("  2. Start a Claude Code session");
}

fn run_dump(session: Option<String>) {
    let session_id = resolve_session(session.as_deref());

    match streamrag_storage::serialize::load(&session_id) {
        Ok(graph) => {
            let nodes = graph.get_all_nodes();
            let edges = graph.get_all_edges();

            let dump = serde_json::json!({
                "session": session_id,
                "node_count": nodes.len(),
                "edge_count": edges.len(),
                "nodes": nodes.iter().map(|n| serde_json::json!({
                    "id": n.id,
                    "name": n.name,
                    "file_path": n.file_path,
                    "node_type": n.node_type.as_str(),
                    "line_start": n.line_start,
                    "line_end": n.line_end,
                })).collect::<Vec<_>>(),
                "edges": edges.iter().map(|e| serde_json::json!({
                    "source": e.source_id,
                    "target": e.target_id,
                    "edge_type": e.edge_type.as_str(),
                })).collect::<Vec<_>>(),
            });

            println!("{}", serde_json::to_string_pretty(&dump).unwrap_or_default());
        }
        Err(e) => {
            eprintln!("error loading graph for session '{}': {}", session_id, e);
            process::exit(1);
        }
    }
}

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------

fn main() {
    let cli = Cli::parse();

    match cli.command {
        Commands::Hook { hook } => run_hook(hook),
        Commands::Query {
            query,
            session,
            json,
        } => run_query(query, session, json),
        Commands::Init { path } => run_init(path),
        Commands::Dump { session } => run_dump(session),
    }
}
