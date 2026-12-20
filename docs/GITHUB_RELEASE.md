# Technical release checks

The public repository excludes all AI conversation exports. Keep them outside version control and do not stage them or their private metadata. The original initialization instructions below apply only to a new, empty repository.

## Connect a fresh checkout

```powershell
$root = Join-Path $HOME 'Downloads\ixigo-final-submission'
Set-Location -LiteralPath $root
if ((Get-Location).Path -ne $root -or (Test-Path .git) -or $env:GIT_DIR -or $env:GIT_WORK_TREE) { throw 'Check location and Git environment' }
git rev-parse --show-toplevel 2>$null
if ($LASTEXITCODE -eq 0) { throw 'Already inside a repository' }
python -B scripts/verify_submission.py
if ($LASTEXITCODE) { throw 'Package verification failed' }
git init -b main
if ($LASTEXITCODE) { throw 'Initialization failed' }
git config --local core.autocrlf false
git remote add origin https://github.com/Rajaryan1228/ixigo-chatbot-assignment.git
git remote -v
$heads = @(git ls-remote --heads origin)
if ($LASTEXITCODE) { throw 'Cannot verify remote' }
$heads
if ($heads.Count) { throw 'Existing history. Follow the existing branch procedure.' }
```

If the remote has an initial commit, stop the fresh checkout procedure before staging. Clone the remote to a separate empty sibling directory, inspect the existing branch and reconcile files there with the owner's approval. Preserve the history. Resolve any overlapping README, license or other files deliberately and refresh the reviewed inventory if the package changes. Example for a remote with main as its branch

```powershell
$review = Join-Path $HOME 'Downloads\ixigo-remote-review'
git clone --branch main https://github.com/Rajaryan1228/ixigo-chatbot-assignment.git $review
if ($LASTEXITCODE) { throw 'Check the remote default branch' }
Set-Location -LiteralPath $review
git log -1 --oneline
git ls-files
git config --local core.autocrlf false
```

If another default branch exists, clone that branch instead and agree on branch naming with the owner first. In a reconciled clone review all retained files and any intended removals before continuing. Never force-push.

## Stage and inspect from the approved working tree

```powershell
python -B scripts/verify_submission.py
if ($LASTEXITCODE) { throw 'Verify inventory first' }
$manifest = 'validation/submission_inventory.json'
$approved = @((Get-Content -Raw -LiteralPath $manifest | ConvertFrom-Json).PSObject.Properties.Name) + $manifest
foreach ($p in $approved) {
    git --literal-pathspecs add -- $p
    if ($LASTEXITCODE) { throw "Cannot stage $p" }
}
git status --short
git diff --cached --stat
git diff --cached --name-status
$indexed = @(git -c core.quotePath=false ls-files)
if (Compare-Object $approved $indexed -CaseSensitive) { throw 'Unexpected index paths' }
foreach ($p in $approved) {
    $disk = git hash-object --no-filters -- $p
    $index = git rev-parse (':' + $p)
    if ($LASTEXITCODE -or $disk -ne $index) { throw "Index mismatch for $p" }
}
git grep --cached -I -l -E -e 'AIza[[:alnum:]_-]{30,}|gsk_[[:alnum:]_-]{24,}|sk-[[:alnum:]_-]{20,}|gh[pousr]_[[:alnum:]]{25,}|github_pat_[[:alnum:]_]{20,}|BEGIN .*PRIVATE KEY|[Bb]earer [[:alnum:]_.-]{16,}|(SARVAM|GEMINI|GROQ|OPENAI)_API_KEY=[[:alnum:]_-]{20,}' -- .
if ($LASTEXITCODE -ne 1) { throw 'Review matching paths or scan failure privately' }
python -B scripts/verify_submission.py
if ($LASTEXITCODE) { throw 'Final verification failed' }
```

This prints matching filenames only. Repeat the separate comprehensive security review for opaque tokens and binary attachments. Inspect the final staged file list and preserve only approved paths. Stop if the remote changed.

## Commit and push only with release approval

```powershell
git commit -m "Submit ShopEase support chatbot evaluation framework"
if ($LASTEXITCODE) { throw 'Commit failed' }
git push -u origin main
if ($LASTEXITCODE) { throw 'Review remote history before proceeding' }
```

For a private repository sign in to GitHub in the browser. Open the main branch, choose Code and Download ZIP, or use the authenticated browser download link below. Verify the extracted files before delivering anything.

```powershell
Start-Process 'https://github.com/Rajaryan1228/ixigo-chatbot-assignment/archive/refs/heads/main.zip'
```
