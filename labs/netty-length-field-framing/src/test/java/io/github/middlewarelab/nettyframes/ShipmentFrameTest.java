package io.github.middlewarelab.nettyframes;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import io.netty.bootstrap.ServerBootstrap;
import io.netty.buffer.ByteBuf;
import io.netty.buffer.Unpooled;
import io.netty.channel.Channel;
import io.netty.channel.ChannelHandlerContext;
import io.netty.channel.ChannelInitializer;
import io.netty.channel.MultiThreadIoEventLoopGroup;
import io.netty.channel.SimpleChannelInboundHandler;
import io.netty.channel.embedded.EmbeddedChannel;
import io.netty.channel.nio.NioIoHandler;
import io.netty.channel.socket.SocketChannel;
import io.netty.channel.socket.nio.NioServerSocketChannel;
import io.netty.handler.codec.LengthFieldBasedFrameDecoder;
import io.netty.handler.codec.LengthFieldPrepender;
import io.netty.handler.codec.TooLongFrameException;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentFrameTest {
    private static final int LENGTH_BYTES = Integer.BYTES;
    private static final int MAX_PAYLOAD = 1024;
    private static final String FIRST = "101|已扫描";
    private static final String SECOND = "102|已扫描";

    @Test
    void fragmentedHeaderAndPayloadThenTwoCompleteFrames() {
        byte[] firstFrame = encode(FIRST);
        byte[] secondFrame = encode(SECOND);
        int partialPayloadEnd = LENGTH_BYTES + 5;
        var channel = new EmbeddedChannel(decoder());
        try {
            assertFalse(channel.writeInbound(Unpooled.wrappedBuffer(firstFrame, 0, 2)));
            assertFalse(channel.writeInbound(Unpooled.wrappedBuffer(firstFrame, 2, partialPayloadEnd - 2)));

            ByteBuf combined = Unpooled.buffer(firstFrame.length - partialPayloadEnd + secondFrame.length)
                    .writeBytes(firstFrame, partialPayloadEnd, firstFrame.length - partialPayloadEnd)
                    .writeBytes(secondFrame);
            assertTrue(channel.writeInbound(combined));
            assertEquals(FIRST, readPayload(channel));
            assertEquals(SECOND, readPayload(channel));
            assertNull(channel.readInbound());
            System.out.printf("Split header and payload buffered; one combined chunk emitted %s and %s%n",
                    FIRST, SECOND);
        }
        finally {
            channel.finishAndReleaseAll();
        }
    }

    @Test
    void acceptsPayloadAtLimitAndRejectsAnOversizedDeclaration() {
        var channel = new EmbeddedChannel(decoder());
        try {
            String maxPayload = "x".repeat(MAX_PAYLOAD);
            assertTrue(channel.writeInbound(Unpooled.wrappedBuffer(encode(maxPayload))));
            assertEquals(maxPayload, readPayload(channel));
            assertThrows(TooLongFrameException.class,
                    () -> channel.writeInbound(Unpooled.buffer(LENGTH_BYTES).writeInt(MAX_PAYLOAD + 1)));
            assertNull(channel.readInbound());
            System.out.println("1024-byte payload accepted; declared size 1025 rejected before reading a payload");
        }
        finally {
            channel.finishAndReleaseAll();
        }
    }

    @Test
    void realTcpEchoKeepsFrameBoundariesAndClosesAnInvalidConnection() throws Exception {
        var ioGroup = new MultiThreadIoEventLoopGroup(2, NioIoHandler.newFactory());
        var rejected = new AtomicInteger();
        try {
            Channel listener = new ServerBootstrap().group(ioGroup).channel(NioServerSocketChannel.class)
                    .childHandler(new ChannelInitializer<SocketChannel>() {
                        @Override
                        protected void initChannel(SocketChannel channel) {
                            channel.pipeline()
                                    .addLast(decoder())
                                    .addLast(new LengthFieldPrepender(ByteOrder.BIG_ENDIAN, LENGTH_BYTES, 0, false))
                                    .addLast(new ShipmentEcho(rejected));
                        }
                    }).bind("127.0.0.1", 0).sync().channel();
            try {
                var endpoint = (InetSocketAddress) listener.localAddress();
                checkEcho(endpoint);
                checkOversizedConnection(endpoint);
                assertEquals(1, rejected.get());
                assertTrue(listener.isActive());
                System.out.println("Loopback TCP returned two decoded frames and closed only the invalid connection");
            }
            finally {
                listener.close().sync();
            }
        }
        finally {
            ioGroup.shutdownGracefully(0, 3, TimeUnit.SECONDS).sync();
        }
    }

    private static void checkEcho(InetSocketAddress endpoint) throws IOException {
        try (var socket = new Socket()) {
            socket.connect(endpoint, 3000);
            socket.setSoTimeout(3000);
            var output = socket.getOutputStream();
            byte[] firstFrame = encode(FIRST);
            output.write(firstFrame, 0, 2);
            output.flush();
            output.write(firstFrame, 2, firstFrame.length - 2);
            output.write(encode(SECOND));
            output.flush();

            var input = new DataInputStream(socket.getInputStream());
            assertEquals(FIRST, readPayload(input));
            assertEquals(SECOND, readPayload(input));
        }
    }

    private static void checkOversizedConnection(InetSocketAddress endpoint) throws IOException {
        try (var socket = new Socket()) {
            socket.connect(endpoint, 3000);
            socket.setSoTimeout(3000);
            var output = new DataOutputStream(socket.getOutputStream());
            output.writeInt(MAX_PAYLOAD + 1);
            output.flush();
            assertEquals(-1, socket.getInputStream().read());
        }
    }

    private static LengthFieldBasedFrameDecoder decoder() {
        return new LengthFieldBasedFrameDecoder(ByteOrder.BIG_ENDIAN, LENGTH_BYTES + MAX_PAYLOAD,
                0, LENGTH_BYTES, 0, LENGTH_BYTES, true);
    }

    private static byte[] encode(String payload) {
        byte[] bytes = payload.getBytes(StandardCharsets.UTF_8);
        return ByteBuffer.allocate(LENGTH_BYTES + bytes.length).putInt(bytes.length).put(bytes).array();
    }

    private static String readPayload(DataInputStream input) throws IOException {
        int length = input.readInt();
        assertTrue(length >= 0 && length <= MAX_PAYLOAD, "Response frame length is within the protocol limit");
        byte[] bytes = new byte[length];
        input.readFully(bytes);
        return new String(bytes, StandardCharsets.UTF_8);
    }

    private static String readPayload(EmbeddedChannel channel) {
        ByteBuf payload = channel.readInbound();
        assertNotNull(payload);
        try {
            return payload.toString(StandardCharsets.UTF_8);
        }
        finally {
            payload.release();
        }
    }

    private static final class ShipmentEcho extends SimpleChannelInboundHandler<ByteBuf> {
        private final AtomicInteger rejected;

        ShipmentEcho(AtomicInteger rejected) {
            this.rejected = rejected;
        }

        @Override
        protected void channelRead0(ChannelHandlerContext context, ByteBuf payload) {
            context.writeAndFlush(payload.retainedDuplicate());
        }

        @Override
        public void exceptionCaught(ChannelHandlerContext context, Throwable cause) throws Exception {
            if (cause instanceof TooLongFrameException) {
                rejected.incrementAndGet();
                context.close();
                return;
            }
            super.exceptionCaught(context, cause);
        }
    }
}
