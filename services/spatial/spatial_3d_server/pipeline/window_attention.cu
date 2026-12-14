/* mlbw_l2 has two heads, sixteen tokens and 32 channels per head. The
   reference FP32 small GEMMs sum two adjacent tiles. One block owns a
   window/head and one warp owns one query. */
__device__ float as_float(unsigned short bits) {
    float value;
    asm("cvt.f32.f16 %0, %1;" : "=f"(value) : "h"(bits));
    return value;
}

extern "C" __global__ void window_attention(const unsigned short *qkv, const unsigned short *bias, unsigned short *out) {
    const int window = blockIdx.x / 2, head = blockIdx.x % 2;
    const int row = threadIdx.x / 32, lane = threadIdx.x % 32;
    const int input = (window * 16 + row) * 192 + head * 32 + lane;
    const float scale = 0.42044820762685725f; // 32^(-1/4)
    const float q = as_float(qkv[input]) * scale;
    __shared__ float keys[32][17];
    __shared__ float values[16][32];
    keys[lane][row] = as_float(qkv[input + 64]) * scale;
    values[row][lane] = as_float(qkv[input + 128]);
    __syncthreads();

    float low = 0, high = 0;
    #pragma unroll
    for (int i = 0; i < 16; ++i) {
        low = fmaf(__shfl_sync(0xffffffff, q, i), keys[i][lane % 16], low);
        high = fmaf(__shfl_sync(0xffffffff, q, i+16), keys[i+16][lane % 16], high);
    }
    const float score = (low + high) + as_float(bias[row*16 + lane%16]);
    float top = score;
    #pragma unroll
    for (int step = 8; step; step /= 2) top = fmaxf(top, __shfl_xor_sync(0xffffffff, top, step));
    float prob = expf(score - top), sum = prob;
    #pragma unroll
    for (int step = 8; step; step /= 2) sum += __shfl_xor_sync(0xffffffff, sum, step);
    prob = __fdiv_rn(prob, sum);

    low = high = 0;
    #pragma unroll
    for (int i = 0; i < 8; ++i) {
        low = fmaf(__shfl_sync(0xffffffff, prob, i), values[i][lane], low);
        high = fmaf(__shfl_sync(0xffffffff, prob, i+8), values[i+8][lane], high);
    }
    float result = low + high;
    unsigned short bits;
    asm("cvt.rn.f16.f32 %0, %1;" : "=h"(bits) : "f"(result));
    out[(window*16+row)*64+head*32+lane] = bits;
}
