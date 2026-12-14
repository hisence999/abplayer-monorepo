
/* Limited-range BT.601, matching the existing FFmpeg packed-RGB input.
   One thread handles two horizontal pixels. Chroma retains six fractional
   bits until the vertical eight-tap bicubic reduction. */
extern "C" __global__ void convert_rows(
    const float *rgb, unsigned char *out, short2 *chroma, int width, int height,
    int batch_stride, int channel_stride, int row_stride, int pixel_stride) {
    const int pair = blockIdx.x * blockDim.x + threadIdx.x;
    const int y = blockIdx.y, b = blockIdx.z;
    if (pair >= width / 2) return;
    const float *p = rgb + b * batch_stride + y * row_stride + 2 * pair * pixel_stride;
    const int pixels = width * height;
    int rsum = 0, gsum = 0, bsum = 0;
    #pragma unroll
    for (int i = 0; i < 2; ++i, p += pixel_stride) {
        const int r = __float2int_rn(p[0] * 255.0f);
        const int g = __float2int_rn(p[channel_stride] * 255.0f);
        const int blue = __float2int_rn(p[2 * channel_stride] * 255.0f);
        const int luma = (8414*r + 16519*g + 3208*blue + 16*32768 + 256) >> 9;
        out[b * (pixels + pixels/2) + y*width + 2*pair+i] = (luma + 32) >> 6;
        rsum += r; gsum += g; bsum += blue;
    }
    const int u = (-4865*rsum - 9528*gsum + 14392*bsum + 256*32768 + 512) >> 10;
    const int v = (14392*rsum - 12061*gsum - 2332*bsum + 256*32768 + 512) >> 10;
    chroma[(b*height+y)*(width/2)+pair] = make_short2(u, v);
}

extern "C" __global__ void subsample_rows(
    const short2 *chroma, unsigned char *out, int width, int height) {
    const int x = blockIdx.x * blockDim.x + threadIdx.x;
    const int y = blockIdx.y, b = blockIdx.z;
    if (x >= width/2) return;
    const int first = 2*y - 3, pixels = width * height;
    const int weights[8] = {-58,-172,492,1786,1786,492,-172,-58};
    // The x86 scaler uses signed high-word products, with a full accumulator
    // for its last output row. Combine clamped boundary taps before rounding.
    const bool last = 2*y+2 >= height;
    int u = last ? 262144 : 7, v = u;
    for (int t = 0; t < 8;) {
        const int row = min(max(first+t, 0), height-1);
        int weight = weights[t++];
        while (t < 8 && min(max(first+t, 0), height-1) == row) weight += weights[t++];
        short2 uv = chroma[(b*height+row)*(width/2)+x];
        int pu = 2*(int)uv.x*weight, pv = 2*(int)uv.y*weight;
        u += last ? pu : (pu >> 16);
        v += last ? pv : (pv >> 16);
    }
    int offset = b*(pixels+pixels/2) + pixels + y*(width/2) + x;
    int shift = last ? 19 : 3;
    out[offset] = min(255,max(0,u >> shift));
    out[offset+pixels/4] = min(255,max(0,v >> shift));
}
