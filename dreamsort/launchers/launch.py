# launch helpers

import os
import subprocess


def launch_ryujinx(exe_path, game_file_path):
    # start ryujinx
    command = [exe_path, game_file_path]
    process = subprocess.Popen(command)
    return process, command


def launch_recomp(exe_path):
    # start recomp
    command = [exe_path]
    process = subprocess.Popen(command, cwd=os.path.dirname(exe_path))
    return process, command


def launch_eden(exe_path):
    # start eden, no game argument on purpose: it boots to the game list
    command = [exe_path]
    process = subprocess.Popen(command, cwd=os.path.dirname(exe_path))
    return process, command
