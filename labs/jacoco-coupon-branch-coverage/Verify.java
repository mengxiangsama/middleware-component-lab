class Verify {
    public static void main(String[] args) {
        if (!Coupon.canUse(10000)) {
            throw new AssertionError("100.00 must qualify");
        }
        if (args[0].equals("both") && Coupon.canUse(9999)) {
            throw new AssertionError("99.99 must not qualify");
        }
    }
}
