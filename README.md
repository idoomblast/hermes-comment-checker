# hermes-comment-checker

Hermes Agent plugin yang menjalankan [`comment-checker`](https://github.com/code-yeongyu/go-claude-code-comment-checker) setiap kali model menulis atau mengedit file, lalu menempelkan hasil review komentar ke tool result sebelum model membacanya.

Kalau model baru saja menulis `# add one` di atas `x = 1 + 1`, hasil tool-nya berubah jadi:

```
{"bytes_written": 18, "verified": true}

---

[comment-checker] Comments detected in this edit. For each one, decide:
1. Pre-existing (only carried along in the edit context): leave it.
2. BDD given/when/then: leave it.
3. Necessary WHY (workaround, security, performance, regex, formula, public API doc): keep it and tell the user why in one line.
4. WHAT that restates the code: remove it and make the code clearer instead.
<comments file="/tmp/demo.py">
	<comment line-number="1"># add one</comment>
</comments>
```

Model melihat itu di turn yang sama, jadi bisa langsung memperbaiki sendiri tanpa nunggu user komplain.

## Cara Kerja

Plugin mendaftarkan satu **middleware `tool_execution`**, bukan `transform_tool_result`. Alasannya teknis:

- `transform_tool_result` bersifat first-non-`None`-wins antar plugin, jadi plugin lain yang juga mengubah result akan kalah/konflik. Middleware komposabel, aman berdampingan.
- Middleware membungkus `next_call(args)`, jadi ia bisa memeriksa argumen asli (`path`, `content`, `new_string`) dan result akhir sekaligus.

Alur per tool call:

1. Tool asli dijalankan (`write_file` atau `patch`).
2. Tool result dicek: harus JSON sukses. `patch` wajib `success: true` dan bukan `no_change`. Error, no-op, dan result non-JSON dilewati.
3. Argumen Hermes dipetakan ke bentuk yang dimengerti binary upstream:
   - `write_file` + `content` → `{"tool_name": "Write", "tool_input": {"file_path", "content"}}`
   - `patch` + `new_string` → `{"tool_name": "Edit", "tool_input": {"file_path", "old_string", "new_string"}}`
4. Binary dipanggil dengan `--prompt '{{comments}}'`, payload JSON lewat stdin, timeout 5 detik.
5. Exit code `2` = ada komentar. Output XML-nya di-dedupe per baris `<comment line-number=`, lalu ditempel ke result asli setelah separator `\n\n---\n\n` plus header berisi 4 aturan keputusan.
6. Exit code selain `2`, timeout, binary hilang, atau exception apa pun → result dibiarkan apa adanya (fail open).

Tool lain (`read_file`, `terminal`, `search_files`, dan `patch` mode V4A) tidak pernah disentuh.

## Instalasi

### 1. Binary upstream

Plugin ini tidak membundel binary-nya. Pasang dulu salah satu:

```bash
# npm
npm install -g @code-yeongyu/comment-checker

# atau bun
bun add -g @code-yeongyu/comment-checker

# atau homebrew (macOS/Linux)
brew tap code-yeongyu/tap && brew install comment-checker
```

Binary juga bisa diambil manual dari [releases upstream](https://github.com/code-yeongyu/go-claude-code-comment-checker/releases) dan ditaruh di `PATH`.

### 2. Plugin

```bash
hermes plugins install idoomblast/hermes-comment-checker --enable
```

Atau manual, kalau mau repo-nya sekaligus jadi working copy:

```bash
git clone https://github.com/idoomblast/hermes-comment-checker ~/.hermes/plugins/comment-checker
hermes plugins enable comment-checker
```

Nama direktori harus `comment-checker` (hyphen), karena loader Hermes memakai nama direktori sebagai plugin ID.

### 3. Aktifkan

```bash
hermes plugins show comment-checker    # status, source, isolation
```

Plugin hanya dimuat di **gateway**, bukan di CLI/TUI satu-shot. Setelah mengubah kode plugin, kode lama tetap jalan sampai gateway melakukan re-discovery:

```bash
hermes plugins disable comment-checker && hermes plugins enable comment-checker
```

Pasangan disable/enable itu yang memicu `reload-plugins` ke gateway tanpa memutus session. `hermes plugins enable` sendirian **tidak** me-reload apa pun kalau plugin sudah enabled, outputnya cuma "already enabled". Kalau gateway belum jalan atau reload ditolak, pakai `hermes gateway restart`.

Untuk memastikan middleware terdaftar tanpa menebak dari `plugins show` (yang melaporkan `Listens: (none)` karena middleware bukan hook):

```bash
hermes plugins validate ~/.hermes/plugins/comment-checker
```

Harus ada baris `✓ declared middleware — matches registrations`.

## Verifikasi

Cek binary dulu, di luar Hermes:

```bash
printf '%s' '{"tool_name":"Write","tool_input":{"file_path":"/tmp/x.py","content":"# add one\nx = 1 + 1\n"}}' \
  | comment-checker --prompt '{{comments}}'
echo "exit=$?"
```

Harus keluar XML `<comments>` dan `exit=2`. Kalau `exit=0` atau command not found, plugin akan fail open dan tidak melakukan apa pun.

Cek end-to-end di Hermes: minta agent menulis file berisi komentar tidak perlu, lalu lihat tool result-nya. Harus ada blok `[comment-checker]` setelah separator.

## Resolusi Binary

`resolve_binary()` mencari di urutan ini:

1. `<home>/.bun/install/global/node_modules/@code-yeongyu/comment-checker-*/bin/comment-checker`
2. `<home>/.npm-global/lib/node_modules/@code-yeongyu/comment-checker-*/bin/comment-checker`
3. `/usr/local/lib/node_modules/@code-yeongyu/comment-checker-*/bin/comment-checker`
4. `/usr/lib/node_modules/@code-yeongyu/comment-checker-*/bin/comment-checker`
5. `shutil.which("comment-checker")`

Glob `comment-checker-*` menangkap paket per-platform (`comment-checker-linux-x64`, `-darwin-arm64`, dan seterusnya), jadi tidak perlu hardcode nama platform. Kalau binary tidak ketemu, `build_note()` langsung return `None` dan plugin tidak melakukan apa-apa.

## Konfigurasi

Tidak ada config. Beberapa nilai di `checker.py` bisa diubah langsung:

| Konstanta | Default | Arti |
|---|---|---|
| `TIMEOUT_SECONDS` | `5` | Batas waktu proses binary. Lewat dari ini dianggap tidak ada komentar. |
| `BLOCK_EXIT_CODE` | `2` | Exit code yang berarti "ada komentar", sesuai kontrak upstream. |
| `SEPARATOR` | `\n\n---\n\n` | Pemisah antara result asli dan catatan. Sama dengan separator plugin lain supaya komposabel. |
| `NOTE_HEADER` | 4 aturan | Teks instruksi yang dibaca model di atas daftar komentar. |

Mau prompt yang lebih keras? Ganti `NOTE_HEADER` dan binary tetap dipanggil dengan `--prompt '{{comments}}'`, jadi format XML-nya tidak berubah.

## Yang Terdeteksi

Deteksi sepenuhnya milik binary upstream (tree-sitter, banyak bahasa). Yang lolos:

- BDD `# given` / `# when` / `# then`
- Direktif linter (`# noqa`, `// @ts-ignore`, `# eslint-disable`)
- Shebang
- Komentar di file non-kode (`.md`, `.txt`, dan seterusnya)

Yang ditandai: komentar yang menjelaskan *apa* yang dilakukan kode, TODO yang tidak pernah dikerjakan, dan kode yang di-comment. Detail lengkap ada di [README upstream](https://github.com/code-yeongyu/go-claude-code-comment-checker).

## Pengembangan

```bash
git clone https://github.com/idoomblast/hermes-comment-checker
cd hermes-comment-checker
pytest            # 12 test, sebagian di-skip kalau binary belum terpasang
ruff check .
```

Test yang butuh binary asli ditandai `@needs_binary` dan otomatis skip kalau `resolve_binary()` mengembalikan `None`. Test lain (fail open saat binary hilang, exception di resolver) jalan tanpa binary.

Catatan soal pytest: nama direktori plugin mengandung hyphen, jadi `pyproject.toml` memakai `--import-mode=importlib`. Tanpa itu, pytest mengimpor `__init__.py` sebagai modul orphan dan relative import-nya gagal. `__init__.py` juga membungkus import-nya dengan `try/except ImportError` untuk alasan yang sama.

## Lisensi

MIT. Lihat [LICENSE](LICENSE).

Binary upstream (`@code-yeongyu/comment-checker`) punya lisensi sendiri, MIT, dibuat oleh [YeonGyu Kim](https://github.com/code-yeongyu). Repo ini hanya adapter Hermes, bukan fork.
