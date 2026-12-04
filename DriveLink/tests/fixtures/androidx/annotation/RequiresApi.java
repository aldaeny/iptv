package androidx.annotation;

// Desktop-JVM compilation only; Android builds use the real AndroidX annotation.
public @interface RequiresApi {
    int value();
}
