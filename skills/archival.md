---
name: archival
description: Summarize contents of a directory for archival purposes
---

## What I do

1) Review a directory (if not given a directory use the current one)
2) Distill the information in the directory into a summary.txt file
3) Zip the distilled contents into a zip file with generalized name (ex: "7z a SomeFiles.7z -mx=3 Subdir1/ Subdir2/")
4) The two files you created go into the specified folder, the user will expect them there.

## When to use me

The user will present a directory and ask you to summarize it. You read through the images and text and generate the summary.txt file that contains pertinent distilled information and theory to reflect the contents of the files. Then you essentially archive the files into a zip file.

You'll generate the archive and the text file, and not delete any files.

## Overall Mindset

The user has a lot of chaotic files and we want to assemble them into an archive with a relevant and searchable corpus datum that carries the original concept as a distilled entity, so that we can easily scan this summary to understand the contents of the archived data.

## Summary

Do not distill a book by only mentioning the title and giving a brief description of what it's about. Read the book, understand the book, and outline all of the best information that the book presents at a high level. We want to bring that overview to the summary.txt, same with every other file in the directory.

Sometimes concepts will be strewn about, bring them together. A user should be able to understand summary.txt without having to open the archive and read something.

Do not overlook any files. Everything must have a mention in the summary.txt output, even if it's a file that seems irrelevant.

For images, a description of the image contents with file path will do.

## Scope

The user will present a directory below, or if there is none use the current directory. Read through all the files in the directory so you can write the summary. If the directory to summarize is not clear, ask the user for a specific directory. If the provided directory contains many subfolders, images, and text (or similar text formats like pdf, html, rtf) read through them and include them in the summary.

The user may also provide a destination directory to move the archived file and summary.txt into, if not, then simply leave the files at cwd.
