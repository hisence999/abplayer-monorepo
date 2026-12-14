# Dot-source before starting the development desktop or standalone services.
$env:ABPLAYER_DATA_DIR = Join-Path (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)) 'abplayer-data'
$env:AVM_DATA_DIR = Join-Path $env:ABPLAYER_DATA_DIR 'avm'
$env:AVM_DB_PATH = Join-Path $env:AVM_DATA_DIR 'library.db'
$env:SPATIAL_DATA_DIR = Join-Path $env:ABPLAYER_DATA_DIR 'spatial'
$env:SPATIAL_AVM_DB = $env:AVM_DB_PATH
$env:AVM_PORT = '18770'
$env:SPATIAL_PORT = '18790'
