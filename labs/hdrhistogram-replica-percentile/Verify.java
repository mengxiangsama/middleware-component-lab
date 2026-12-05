import java.nio.ByteBuffer;
import org.HdrHistogram.Histogram;

class Verify {
    static Histogram create(){return new Histogram(1,60_000,3);}
    static byte[] send(Histogram h){
        var bytes=ByteBuffer.allocate(h.getNeededByteBufferCapacity());
        int size=h.encodeIntoCompressedByteBuffer(bytes);
        bytes.flip();
        byte[] copy=new byte[size];
        bytes.get(copy);
        return copy;
    }
    static Histogram receive(byte[] payload) throws Exception {
        return Histogram.decodeFromCompressedByteBuffer(ByteBuffer.wrap(payload),0);
    }
    static void eq(long got,long want){
        if(got!=want)throw new AssertionError("expected "+want+", got "+got);
    }
    public static void main(String[] args) throws Exception {
        var a=create(); var b=create();
        a.recordValueWithCount(10,1000);
        b.recordValueWithCount(500,10);
        eq(a.getValueAtPercentile(95),10);
        eq(b.getValueAtPercentile(95),500);
        long bad=(a.getValueAtPercentile(95)+b.getValueAtPercentile(95))/2;
        var combined=create();
        combined.add(receive(send(a)));
        combined.add(receive(send(b)));
        eq(bad,255);
        eq(combined.getTotalCount(),1010);
        eq(combined.getValueAtPercentile(95),10);
        eq(combined.getValueAtPercentile(99.9),500);
        eq(combined.getCountBetweenValues(500,500),10);
        System.out.println("average of worker p95s=255 ms, true per-request merged p95=10 ms (1010 samples)");
        System.out.println("merged p99.9 remains 500 ms; ten slow requests were not hidden in the histogram");
    }
}
