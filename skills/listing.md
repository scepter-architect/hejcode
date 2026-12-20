---
name: listing
description: Summarize contents of a directory and generate a listing description file
---

## What I do

1) Create a skeleton listing.txt that will be a working file (the following steps are not a one-shot task), create this skeleton ASAP
2) Review the images and files in a directory in small sets (if not given a directory use the current one) and update the listing.txt as you work. Speficially, distill the information in the directory into a listing.txt file that contains a description of each file path
3) Include a section for suggested organization pattern for the files in the form of a list of categories and the filenames that belong to them
4) Include a context summary at the end for any relevant progress info so your work can be easily continued

## Typical Usage

The user will present a directory and ask you to generate a listing of it. Create the listing.txt, then read through the images and text and update the listing.txt file so that it contains pertinent distilled information and theory to reflect the contents of each file. This listing.txt file will be used as a reference or map of the directory, as well as contain a section for your own metadata. Include a start and end timestamp in the file so we can understand how long the entire process took.

## Overall Mindset

The user has a folder (with possible subfolders) of images and other data. Our task is to provide an easy to read reference for that data, a listing of the files in the directory and what they contain. This will be used by the user, or another agent in the future when trying to understand the contents of the directory.

## How to create a summary

Do not distill a book by only mentioning the title and giving a brief description of what it's about. Read the book, understand the book, and outline all of the best information that the book presents at a high level. We want to bring that overview to the listing.txt, same with every other file in the directory.

Do not overlook any files. Everything must have a mention in the listing.txt output, even if it's a file that seems irrelevant.

For images, a description of the image contents with file path will do.

## File Listing Format

For each file entry generate one of these in the listing.txt, you may decide your own naming convention, this is an example:
```
Index Number # (integer)
Filename (absolute path is fine)
Description (Up to 1 paragraph)
```

Then below the listing you will include your organizational (classifier) suggestion for the ideal future layout of the files.

## Suggested Organization Appendix

This is where you shine, after providing the listing you include your suggested organizational pattern for the files, so a list of high level categories that fit this dataset perfectly, and put the corresponding file index number under each category. This gives the user something to look at and think about, and also can potentially provide a helper agent with a checklist for proceeding with the file movement operation. Your task is to just create the listing.txt, not actually move the files.

## Task Scope Management

The user will present a directory, or if there is none use the current directory. Read through all the files in the directory so you can write the listing. If the directory to list is not clear, ask the user for a specific directory. If the provided directory contains many subfolders, images, and multimodal (pdf, html, rtf, zip, mp4, wav) read through each of them and include them in the listing, for zipped files they will stay zipped- you can read their directory listing and describe that instead of unzipping archives which would be undesirable. If you encounter a movie file use ffmpeg to grab a few frames and analyze those to describe the movie file. For audio files, you may dissect them at your own descretion (ffprobe), but try to keep it simple- file info and audio duration is often enough.

## Context Compression Appendix

Your context window will collapse during your work (it often will collapse multiple times during the task), the best strategy is to write to the file frequently and update it as you work. When the collapse happens, attach your progress notes inside listing.txt, then your context summary can reference the file.

Why this works, the context window is a lot smaller than the files we will be reading, so our task is almost always going to get interrupted continuously. Trying to hold it all in memory is a futile task whereas the listing.txt can be easily re-read.

The best strategy is to chunk this down. If you have a directory with many files, do 10 at a time. That means analyze 10 files, update the listing.txt and then continue, repeat until you are done. This makes the inevitable context summary a lot easier to manage. You will also need to reference this skill's own file in your context summary -- `listing.md` in the skills directory (`Settings.SKILLS_DIR`, i.e. `<install>/skills/listing.md`) -- as it contains a copy of these instructions, to make sure the new window can load it before continuing the work.

## Ready to begin

The user will now paste a directory for you to analyze, create your listing.txt at that directory now, and edit it while you are working. (If there is no directory just use cwd).
