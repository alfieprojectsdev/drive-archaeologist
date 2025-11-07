"""
Core scanner implementation with resume capability and progress tracking.
Streams results to JSONL format for memory efficiency.
"""

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

from .utils.checkpoint import CheckpointManager
from .utils.paths import sanitize_for_json, should_skip_path

console = Console()


class DeepScanner:
    """
    Recursively scan a directory tree and output file metadata to JSONL.

    Features:
    - Streaming JSONL output (memory-efficient)
    - Resume capability via checkpoints
    - Progress tracking with rich
    - Error handling (skip unreadable files)
    - Cross-platform path handling
    """

    def __init__(self, root_path: Path, output_file: Optional[Path] = None, resume: bool = False):
        """
        Initialize scanner.

        Args:
            root_path: Directory to scan
            output_file: Output JSONL file (default: scan_<name>_<timestamp>.jsonl)
            resume: Whether to resume a previous scan
        """
        self.root = Path(root_path).resolve()
        self.timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.scan_id = self.root.name.replace("/", "_").replace("\\", "_")

        # Output files
        if output_file:
            self.output_file = Path(output_file)
        else:
            self.output_file = Path(f"scan_{self.scan_id}_{self.timestamp}.jsonl")

        self.log_file = self.output_file.with_suffix(".log")

        # Checkpoint manager for resume capability
        self.checkpoint = CheckpointManager(self.scan_id) if resume else None

        # Statistics
        self.file_count = 0
        self.error_count = 0
        self.skipped_count = 0
        self.start_time = time.time()

    def log(self, message: str, level: str = "INFO"):
        """Log message to file and optionally console"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_line = f"[{timestamp}] {message}"

        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(log_line + "\n")

    def scan(self):
        """Main scanning loop with progress tracking"""
        self.log(f"Starting deep scan of: {self.root}")
        self.log(f"Output: {self.output_file}")
        self.log(f"Log: {self.log_file}")

        console.print(f"[bold blue]Scanning:[/bold blue] {self.root}")
        console.print(f"[bold green]Output:[/bold green] {self.output_file}")

        # Open output file in append mode (for resume capability)
        mode = "a" if self.checkpoint else "w"

        with open(self.output_file, mode, encoding="utf-8") as outfile:
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                BarColumn(),
                TextColumn("[progress.percentage]{task.completed} files"),
                TimeElapsedColumn(),
                console=console,
            ) as progress:
                task = progress.add_task("[cyan]Scanning...", total=None)

                # Recursively traverse directory tree
                for filepath in self.root.rglob("*"):
                    # Skip if already scanned (resume mode)
                    if self.checkpoint and self.checkpoint.is_scanned(filepath):
                        continue

                    # Skip system directories and special files
                    if should_skip_path(filepath):
                        self.skipped_count += 1
                        continue

                    # Only process files (not directories)
                    if filepath.is_file():
                        try:
                            metadata = self._extract_metadata(filepath)

                            # Write as JSON Lines (one JSON object per line)
                            outfile.write(json.dumps(metadata, ensure_ascii=False) + "\n")
                            outfile.flush()  # Force write to disk immediately

                            self.file_count += 1
                            progress.update(
                                task,
                                advance=1,
                                description=f"[cyan]Scanning... ({self.file_count} files)",
                            )

                            # Checkpoint every 1000 files
                            if self.checkpoint and self.file_count % 1000 == 0:
                                self.checkpoint.mark_scanned(filepath)
                                self.checkpoint.save_checkpoint()
                                self.log(f"Checkpoint saved ({self.file_count} files)")

                        except PermissionError:
                            self.error_count += 1
                            self.log(f"Permission denied: {filepath}")
                        except OSError as e:
                            self.error_count += 1
                            self.log(f"OS error on {filepath}: {e}")
                        except Exception as e:
                            self.error_count += 1
                            self.log(f"Unexpected error on {filepath}: {e}")

        self._print_summary()

    def _extract_metadata(self, filepath: Path) -> dict:
        """
        Extract file metadata (fast operations only).

        Args:
            filepath: Path to file

        Returns:
            Dictionary with file metadata
        """
        stat = filepath.stat()

        return {
            "path": sanitize_for_json(str(filepath.absolute())),
            "name": filepath.name,
            "extension": filepath.suffix.lower(),
            "size_bytes": stat.st_size,
            "size_mb": round(stat.st_size / (1024 * 1024), 2),
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            "created": datetime.fromtimestamp(stat.st_ctime).isoformat(),
            "parent_dir": sanitize_for_json(str(filepath.parent)),
            "depth": len(filepath.relative_to(self.root).parts),
            "scan_timestamp": datetime.now().isoformat(),
        }

    def _print_summary(self):
        """Print final statistics"""
        elapsed = time.time() - self.start_time
        elapsed_str = time.strftime("%H:%M:%S", time.gmtime(elapsed))
        rate = self.file_count / elapsed if elapsed > 0 else 0

        console.print("\n" + "=" * 60)
        console.print("[bold green]Scan Complete![/bold green]")
        console.print(f"[bold]Files processed:[/bold] {self.file_count:,}")
        console.print(f"[bold]Files skipped:[/bold] {self.skipped_count:,}")
        console.print(f"[bold yellow]Errors:[/bold yellow] {self.error_count}")
        console.print(f"[bold]Time elapsed:[/bold] {elapsed_str}")
        console.print(f"[bold]Rate:[/bold] {rate:.1f} files/sec")
        console.print(f"[bold green]Results:[/bold green] {self.output_file}")
        console.print(f"[bold blue]Log:[/bold blue] {self.log_file}")
        console.print("=" * 60 + "\n")

        self.log("=" * 60)
        self.log("Scan Complete!")
        self.log(f"Files processed: {self.file_count:,}")
        self.log(f"Files skipped: {self.skipped_count:,}")
        self.log(f"Errors: {self.error_count}")
        self.log(f"Time elapsed: {elapsed_str}")
        self.log(f"Rate: {rate:.1f} files/sec")
        self.log("=" * 60)
