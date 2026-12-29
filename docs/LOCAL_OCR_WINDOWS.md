# Windows E: local English OCR

This dependency is for the personal Study for Baby installation only. It does not require Docker, a cloud model, or a system-wide Tesseract installation.

## Reproduce the verified runtime

From the personal repository on E:, in PowerShell:

```powershell
.\scripts\install-local-ocr.ps1
.\scripts\verify-local-ocr.ps1
```

The files remain under E:\study-for-baby-tools\tesseract-5.5.3-verified. The installer script downloads the pinned artifacts, compares byte sizes and SHA-256, extracts only Tesseract, its DLLs and license/README files, downloads the pinned English language model, and verifies the exact 60-file runtime. It never runs a vendor installer or changes the machine/user PATH, registry, service configuration, application directory, or database. Existing verified runtime is reused. If a download or hash check fails, stop; do not run an unchecked installer, replace a verified file, or delete a directory used by another application.

Sources and pinned versions:

- [Tesseract 5.5.3 official release assets](https://github.com/tesseract-ocr/tesseract/releases/expanded_assets/5.5.3) (Windows installer 26,573,224 bytes, SHA-256 `bee9e3434bd94fd65387d9be28cd467a41f61b1275383b55b0f59a1331270ae4`); the [Microsoft WinGet manifest](https://github.com/microsoft/winget-pkgs/blob/master/manifests/t/tesseract-ocr/tesseract/5.5.3/tesseract-ocr.tesseract.installer.yaml) agrees.
- [7-Zip 26.06 official release assets](https://github.com/ip7z/7zip/releases/expanded_assets/26.06): 7zr and x64 package digests are in scripts/local-ocr-lock.json. The extraction uses 7zr and extracted 7z.exe/7z.dll, not the installer.
- [tessdata_fast 4.1.0 English model](https://github.com/tesseract-ocr/tessdata_fast/blob/4.1.0/eng.traineddata): 4,113,088 bytes, Git blob `bbef4675053b5b468cdb477053e28b1c698ba08e`, SHA-256 `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2`.

Windows reported Authenticode UnknownError for the Tesseract package/extracted executable (publisher certificate subject University of Mannheim), so this is not a claim of a valid Windows signature chain. The downloaded artifact matched both official release and WinGet SHA-256 and the extracted files are pinned individually.

## Explicitly enable during a separately authorized runtime cutover

```powershell
.\scripts\start-local.ps1 -UseLocalOCR
```

The default startup clears inherited OCR settings. The explicit flag verifies all runtime files and pins the file lock SHA-256 for the local FastAPI process. Every OCR request verifies executable/model hashes and the configured runtime lock, refuses missing/unlisted/modified binaries, uses a limited child environment, and accepts only bounded English raster PDF page input over stdin. No page, raw media or extracted text is sent to an external OCR provider; the mode is disabled in a public pilot. Actual scanned PDF text is a draft, not a verified transcript or assessment. The guardian must compare the original and explicitly save corrected text before preparing the original activity. Existing course snapshots retain their reviewed source.

## Acceptance

Independent native Windows E-drive PostgreSQL 18.7; actual Tesseract v5.5.3.20260724 CPU and 390px Chrome; synthetic image-only PDF, English text recognized; real workbook fixture produced a minor error, corrected by guardian and then saved, marked original-region and published, refreshed pinned page and verified ungraded workbook attempt. Actual deployment of the latest application and real handset checks remain separate.
