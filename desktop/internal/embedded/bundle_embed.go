//go:build embed_bundle

package embedded

import _ "embed"

//go:embed assets/spatial-3d-server.zip
var SpatialZip []byte

//go:embed assets/avm-server.zip
var AvmZip []byte

//go:embed assets/uv.zip
var UVZip []byte

//go:embed assets/ffmpeg.zip
var FFmpegZip []byte

//go:embed assets/adb.zip
var ADBZip []byte

//go:embed assets/python.zip
var PythonZip []byte

//go:embed assets/avm-wheels.zip
var AvmWheelsZip []byte

//go:embed assets/spatial-vendor.zip
var SpatialVendorZip []byte
