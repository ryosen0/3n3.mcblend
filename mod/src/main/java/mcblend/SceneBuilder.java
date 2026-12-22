package mcblend;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.StairBlock;
import net.minecraft.world.level.block.state.BlockState;

/** Builds the small verification scene (grass, leaves, stairs, fences, glass, flowers). */
public final class SceneBuilder {
    private SceneBuilder() {
    }

    public static void build(ServerLevel level, BlockPos origin) {
        // Tinted grass blocks
        for (int x = 0; x <= 2; x++) {
            set(level, origin, x, 0, 0, Blocks.GRASS_BLOCK.defaultBlockState());
        }
        // Tinted cutout leaves
        for (int x = 0; x <= 1; x++) {
            set(level, origin, x, 0, 1, Blocks.OAK_LEAVES.defaultBlockState());
        }
        set(level, origin, 2, 0, 1, Blocks.OAK_PLANKS.defaultBlockState());
        // Stairs (rotated states)
        set(level, origin, 3, 0, 0, Blocks.OAK_STAIRS.defaultBlockState().setValue(StairBlock.FACING, Direction.EAST));
        set(level, origin, 4, 0, 0, Blocks.OAK_STAIRS.defaultBlockState().setValue(StairBlock.FACING, Direction.WEST));
        set(level, origin, 3, 0, 1, Blocks.OAK_STAIRS.defaultBlockState().setValue(StairBlock.FACING, Direction.SOUTH));
        // Connected fence line with a corner
        set(level, origin, 0, 0, 2, Blocks.OAK_FENCE.defaultBlockState());
        set(level, origin, 1, 0, 2, Blocks.OAK_FENCE.defaultBlockState());
        set(level, origin, 2, 0, 2, Blocks.OAK_FENCE.defaultBlockState());
        set(level, origin, 2, 0, 3, Blocks.OAK_FENCE.defaultBlockState());
        // Translucent glass
        for (int x = 5; x <= 6; x++) {
            for (int z = 1; z <= 2; z++) {
                set(level, origin, x, 0, z, Blocks.GLASS.defaultBlockState());
            }
        }
        // Flowers on the existing flat ground (y = origin.y - 1 is grass)
        set(level, origin, 5, 0, 0, Blocks.POPPY.defaultBlockState());
        set(level, origin, 6, 0, 0, Blocks.DANDELION.defaultBlockState());
    }

    /** High-contrast checkerboard wall used by the camera alignment scene. */
    public static void buildCameraCourse(ServerLevel level, BlockPos origin) {
        BlockState[] colors = {
            Blocks.RED_WOOL.defaultBlockState(),
            Blocks.WHITE_WOOL.defaultBlockState(),
            Blocks.LIME_WOOL.defaultBlockState(),
            Blocks.BLACK_WOOL.defaultBlockState()
        };
        for (int y = 0; y <= 5; y++) {
            for (int x = 0; x <= 8; x++) {
                int idx = ((x / 2) + (y / 2)) % colors.length;
                set(level, origin, x, y, 8, colors[idx]);
            }
        }
        for (int y = 0; y <= 7; y++) {
            set(level, origin, 0, y, 5, Blocks.OAK_PLANKS.defaultBlockState());
            set(level, origin, 8, y, 5, Blocks.STONE.defaultBlockState());
        }
    }

    /** Fluid + emission validation scene: lake, flowing water/waterfall, lava, waterlogged stairs, plants, lights. */
    public static void buildFluidScene(ServerLevel level, BlockPos origin) {
        BlockState stone = Blocks.STONE.defaultBlockState();
        BlockState water = Blocks.WATER.defaultBlockState();
        for (int x = -1; x <= 6; x++) {
            for (int z = -1; z <= 5; z++) {
                boolean border = x == -1 || x == 6 || z == -1 || z == 5;
                for (int dy = 0; dy <= 1; dy++) {
                    set(level, origin, x, dy, z, border ? stone : water);
                }
            }
        }
        set(level, origin, 1, 0, 2, Blocks.SEAGRASS.defaultBlockState());
        set(level, origin, 1, 1, 2, Blocks.SEAGRASS.defaultBlockState());
        set(level, origin, 3, 0, 1, Blocks.KELP.defaultBlockState());
        set(level, origin, 3, 1, 1, Blocks.KELP_PLANT.defaultBlockState());

        for (int x = 9; x <= 10; x++) {
            for (int z = 1; z <= 3; z++) {
                for (int dy = 0; dy <= 2; dy++) {
                    set(level, origin, x, dy, z, stone);
                }
            }
        }
        set(level, origin, 9, 3, 2, water);
        set(level, origin, 9, 3, 1, water);

        for (int x = 14; x <= 17; x++) {
            for (int z = 1; z <= 3; z++) {
                boolean border = x == 14 || x == 17 || z == 1 || z == 3;
                set(level, origin, x, 0, z, border ? stone : Blocks.LAVA.defaultBlockState());
            }
        }

        set(level, origin, 7, 0, 6, Blocks.OAK_STAIRS.defaultBlockState()
            .setValue(StairBlock.FACING, Direction.EAST).setValue(StairBlock.WATERLOGGED, true));
        set(level, origin, 8, 0, 6, Blocks.OAK_STAIRS.defaultBlockState()
            .setValue(StairBlock.FACING, Direction.WEST).setValue(StairBlock.WATERLOGGED, true));

        set(level, origin, 0, 0, 10, Blocks.GLOWSTONE.defaultBlockState());
        set(level, origin, 2, 0, 10, Blocks.SEA_LANTERN.defaultBlockState());
        set(level, origin, 4, 0, 10, Blocks.LANTERN.defaultBlockState());
        set(level, origin, 5, 0, 10, Blocks.TORCH.defaultBlockState());
        set(level, origin, 6, 0, 10, Blocks.SHROOMLIGHT.defaultBlockState());
        set(level, origin, 7, 0, 10, Blocks.OCHRE_FROGLIGHT.defaultBlockState());
    }

    private static void set(ServerLevel level, BlockPos origin, int x, int dy, int z, BlockState state) {
        level.setBlock(origin.offset(x, dy, z), state, 3);
    }

    public record Bounds(BlockPos min, BlockPos max) {
        public static Bounds around(BlockPos origin) {
            return new Bounds(origin.offset(-1, -1, -1), origin.offset(8, 3, 6));
        }
    }
}
