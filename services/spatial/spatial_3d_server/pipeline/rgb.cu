
/* Match CPU float32 division by using the 256 precomputed RGB levels. */
extern "C" __global__ void normalize(
    const unsigned char *rgb, const float *levels, float *out, int pixels, int batch, int planar) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= pixels * batch) return;
    const int base = planar ? i / pixels * 3*pixels + i % pixels : 3*i;
    const int stride = planar ? pixels : 1;
    #pragma unroll
    for (int c = 0; c < 3; ++c) out[base+c*stride] = levels[rgb[3*i+c]];
}
