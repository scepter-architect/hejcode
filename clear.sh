#!/bin/bash
clear
echo "Pre:"
ls logs/
rm -rf logs/*.txt
echo "Post:"
ls -l logs/
