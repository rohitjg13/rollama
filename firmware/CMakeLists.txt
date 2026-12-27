cmake_minimum_required(VERSION 3.16)
set(PROJECT_VER "0.4.0")  # or else it takes this from Git, and every commit gives another file
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(board)
