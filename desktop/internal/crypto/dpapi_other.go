//go:build !windows

package crypto

import "errors"

// Protect is unsupported on non-Windows platforms in this build.
func Protect(plaintext []byte) ([]byte, error) {
	return nil, errors.New("DPAPI encryption requires Windows")
}

// Unprotect is unsupported on non-Windows platforms in this build.
func Unprotect(ciphertext []byte) ([]byte, error) {
	return nil, errors.New("DPAPI decryption requires Windows")
}
