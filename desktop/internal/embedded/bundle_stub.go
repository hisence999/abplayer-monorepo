//go:build !embed_bundle

package embedded

// Stub build without binary blobs so plain `go test` / `go build` works cleanly on a fresh git clone.
var (
	SpatialZip []byte
	AvmZip     []byte
	UVZip      []byte
	FFmpegZip        []byte
	ADBZip           []byte
	PythonZip        []byte
	AvmWheelsZip     []byte
	SpatialVendorZip []byte
)
